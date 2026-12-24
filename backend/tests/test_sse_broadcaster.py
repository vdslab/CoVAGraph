from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.llm import events


def _event(name, n=0):
    return {"event": name, "data": str(n)}


def _drain(queue):
    items = []
    while not queue.empty():
        items.append(queue.get_nowait())
    return items


@pytest.mark.asyncio
async def test_a_buffer_within_bounds_replays_whole_and_stays_subscribed():
    broadcaster = events.Broadcaster()
    sent = [_event("message_chunk", i) for i in range(3)]
    for event in sent:
        await broadcaster.put(event)

    queue = await broadcaster.subscribe()

    assert _drain(queue) == sent
    assert queue in broadcaster._subscribers


@pytest.mark.asyncio
async def test_an_overflowed_buffer_replays_state_events_then_resyncs():
    broadcaster = events.Broadcaster()
    await broadcaster.put(_event("render_update"))
    for i in range(events.PENDING_BUFFER_SIZE + 50):
        await broadcaster.put(_event("message_chunk", i))
    await broadcaster.put(_event("message_complete"))

    queue = await broadcaster.subscribe()
    replay = _drain(queue)

    assert replay[:-1] == [_event("render_update"), _event("message_complete")]
    assert replay[-1] is events.RESYNC
    # Events until the client reconnects wait for that connection.
    assert queue not in broadcaster._subscribers
    await broadcaster.put(_event("usage_update"))
    reconnected = await broadcaster.subscribe()
    assert _drain(reconnected) == [_event("usage_update")]


@pytest.mark.asyncio
async def test_a_subscriber_too_far_behind_is_told_to_resync():
    broadcaster = events.Broadcaster()
    with patch.object(events, "SUBSCRIBER_QUEUE_SIZE", 2):
        queue = await broadcaster.subscribe()
    for i in range(3):
        await broadcaster.put(_event("message_chunk", i))

    assert _drain(queue) == [events.RESYNC]
    assert queue not in broadcaster._subscribers
    assert list(broadcaster._pending) == [_event("message_chunk", 2)]


@pytest.mark.asyncio
async def test_stream_ends_at_resync():
    broadcaster = events.Broadcaster()
    events.event_broadcasters[987654] = broadcaster
    try:
        broadcaster._overflowed = True
        await broadcaster.put(_event("render_update"))
        request = MagicMock()
        request.is_disconnected = AsyncMock(return_value=False)

        received = [e async for e in events.event_generator(987654, request)]
    finally:
        events.event_broadcasters.pop(987654, None)

    # The comment opens the stream through a buffering proxy.
    assert received == [{"comment": "connected"}, _event("render_update")]
