import asyncio
import time
from collections import deque
from typing import AsyncGenerator

from fastapi import Request

# Global event broadcasters
# Key: chat_id, Value: Broadcaster
event_broadcasters = {}

# Events emitted before the first subscriber connects are buffered up to this
# many entries and replayed on subscribe, so the client doesn't lose the
# beginning of a stream that started between POST /process and GET /stream.
PENDING_BUFFER_SIZE = 200

# Events queued for one connected subscriber that has not read them yet. A
# subscriber this far behind is dropped and told to resync rather than allowed
# to hold the producer (the agent loop) back or grow without bound.
SUBSCRIBER_QUEUE_SIZE = 1000

# Per-token events. Once the buffer overflows they are the ones discarded: the
# replay that follows is a resync, and the stored reply (or message_complete,
# which carries the whole text) replaces whatever they would have built.
STREAMING_EVENTS = frozenset({"message_chunk", "thinking_stream"})

# Broadcasters idle longer than this are pruned from event_broadcasters.
# Producers hold a direct reference for the duration of a background task,
# so eviction must wait until the task is certainly finished.
IDLE_EVICTION_SECONDS = 3600

# Queued in place of an event when a subscriber has missed events: the stream
# then ends, the browser's EventSource reconnects on its own, and the frontend
# resyncs from the stored messages on reopening (ADR 0037).
RESYNC = object()


class Broadcaster:
    def __init__(self):
        self._subscribers = set()
        self._pending = deque()
        # Events were dropped from `_pending`; its replay is incomplete.
        self._overflowed = False
        self.last_activity = time.monotonic()

    async def subscribe(self) -> asyncio.Queue:
        self.last_activity = time.monotonic()
        queue = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
        # Replay events emitted while nobody was listening. A replay that lost
        # events ends with RESYNC instead of passing for the whole stream.
        while self._pending:
            queue.put_nowait(self._pending.popleft())
        if self._overflowed:
            # Not subscribed: events until the client reconnects are buffered
            # for that connection instead of dying with this one.
            self._overflowed = False
            queue.put_nowait(RESYNC)
            return queue
        self._subscribers.add(queue)
        return queue

    async def unsubscribe(self, queue: asyncio.Queue):
        self.last_activity = time.monotonic()
        if queue in self._subscribers:
            self._subscribers.remove(queue)

    def is_idle_since(self, cutoff: float) -> bool:
        """No subscriber, and no activity since the monotonic time `cutoff`."""
        return not self._subscribers and self.last_activity < cutoff

    def _buffer(self, event: dict) -> None:
        """Keep an event for the next subscriber, within PENDING_BUFFER_SIZE.

        On overflow the per-token events go first, then the oldest of the
        rest; either way the replay is marked as needing a resync.
        """
        if len(self._pending) >= PENDING_BUFFER_SIZE:
            self._overflowed = True
            self._pending = deque(
                e for e in self._pending if e.get("event") not in STREAMING_EVENTS
            )
        if self._overflowed and event.get("event") in STREAMING_EVENTS:
            return
        if len(self._pending) >= PENDING_BUFFER_SIZE:
            self._pending.popleft()
        self._pending.append(event)

    async def put(self, event: dict):
        """Broadcast event to all subscribers."""
        self.last_activity = time.monotonic()
        if not self._subscribers:
            self._buffer(event)
            return

        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # Too far behind to catch up from events: end its stream with
                # RESYNC; it reconnects and recovers from the stored messages.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(RESYNC)
                self._subscribers.discard(queue)
                if not self._subscribers:
                    # Events from here on wait for the reconnecting client.
                    self._buffer(event)


def _prune_idle_broadcasters():
    cutoff = time.monotonic() - IDLE_EVICTION_SECONDS
    for chat_id, broadcaster in list(event_broadcasters.items()):
        if broadcaster.is_idle_since(cutoff):
            del event_broadcasters[chat_id]


async def get_event_queue(chat_id: int) -> Broadcaster:
    """The chat's broadcaster; producers `await queue.put(event)` on it."""
    _prune_idle_broadcasters()
    if chat_id not in event_broadcasters:
        event_broadcasters[chat_id] = Broadcaster()
    return event_broadcasters[chat_id]


async def event_generator(chat_id: int, request: Request) -> AsyncGenerator[dict, None]:
    """Generate SSE events for a chat."""
    broadcaster = await get_event_queue(chat_id)
    queue = await broadcaster.subscribe()

    try:
        # A proxy (Cloudflare Tunnel) holds the response until its first byte,
        # so without this the browser sees the stream open only at the first
        # ping, 15 seconds later, and a sample link waits that long to load.
        yield {"comment": "connected"}
        while True:
            if await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            if event is RESYNC:
                # Ending the stream makes the browser reconnect, and the
                # frontend resyncs on reopening a lost connection.
                break
            yield event
    finally:
        await broadcaster.unsubscribe(queue)
