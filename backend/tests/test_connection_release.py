"""A turn holds no database connection while it waits (ADR 0088).

Eight simultaneous turns once emptied the pool and froze the whole server.
"""

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import end_transaction
from app.services import view_versions
from app.services.llm import tool_executor
from app.services.llm.engine import CoVAGraphAgent
from app.services.llm.providers.types import StreamChunk
from common import models


@pytest.fixture
def pooled(tmp_path):
    """A session on a real pool, whose checked-out connections can be counted."""
    engine = create_engine(f"sqlite:///{tmp_path}/pool.db")
    models.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    db.add_all(
        [
            models.User(id=1, username="u", hashed_password="x"),
            models.Network(id=1, name="n"),
            models.Chat(id=1, user_id=1, network_id=1, name="c"),
        ]
    )
    db.commit()
    yield db, engine.pool.checkedout
    db.close()
    engine.dispose()


def _hold(db, checkedout):
    db.get(models.Chat, 1)
    assert checkedout() == 1


def test_end_transaction_accepts_no_database():
    end_transaction(None)


async def test_released_while_the_model_answers(pooled):
    db, checkedout = pooled
    agent = CoVAGraphAgent(db=db)
    _hold(db, checkedout)
    seen = []

    async def stream():
        seen.append(checkedout())
        yield StreamChunk(text="hi")

    with patch.object(agent, "_emit_message_chunk", AsyncMock()):
        await agent._consume_stream(stream(), None)
    assert seen == [0]


async def test_released_while_a_tool_runs(pooled):
    db, checkedout = pooled
    _hold(db, checkedout)
    seen = []

    async def execute(*args, **kwargs):
        seen.append(checkedout())
        return {}

    with patch.object(tool_executor.mcp_client, "execute_tool", execute):
        await tool_executor.ToolExecutor(db).run(
            "layout_spring", {}, chat_id=1, session=None
        )
    assert seen == [0]


async def test_released_while_a_view_is_snapshot(pooled):
    db, checkedout = pooled
    seen = []

    async def snapshot(network_id):
        seen.append((network_id, checkedout()))
        return {}

    with patch.object(view_versions.network_service, "view_snapshot", snapshot):
        await view_versions.record(db, 1, "turn")
    assert seen == [(1, 0)]
