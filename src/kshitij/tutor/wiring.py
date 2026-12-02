"""Mounting the tutor on the chat service (B32 decision 3): its own gateway (8 s timeout and
one retry for the chat tier, §7.1), the checkpointer's pool, the graph, the screen, and the
routes. A service without `tutor_enabled` (the API, the worker) has none of it."""

from decimal import Decimal

from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from kshitij.kernel.config import Settings
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Ledger
from kshitij.llm.routing import load_routing
from kshitij.resilience import RetryPolicy
from kshitij.tutor import agent, api, guards

CHAT_TIMEOUT_SECONDS = 8.0
CHAT_RETRY = RetryPolicy(attempts=2, base_delay=0.2, max_delay=0.5)


def install(app: FastAPI, settings: Settings) -> None:
    state = app.state
    state.tutor_gateway = Gateway(
        state.gateway.provider,
        Ledger(state.pool),
        load_routing(),
        settings.service_name,
        Decimal(settings.llm_daily_cap_usd),
        (settings.vertex_location, settings.vertex_fallback_location),
        retry_policy=CHAT_RETRY,
        timeout_seconds=CHAT_TIMEOUT_SECONDS,
    )
    # The checkpointer wants autocommit, dict rows and no prepared statements.
    state.tutor_pool = AsyncConnectionPool[AsyncConnection[dict[str, object]]](
        settings.database_url,
        min_size=0,
        max_size=2,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    state.tutor_screen = (
        guards.ModelArmor(settings.model_armor_template)
        if settings.model_armor_template
        else guards.NoScreen()
    )
    state.tutor_busy = set()
    app.include_router(api.router)


async def start(app: FastAPI) -> None:
    """At startup, inside the event loop the checkpointer binds to."""
    state = app.state
    await state.tutor_pool.open(wait=False)
    saver = AsyncPostgresSaver(state.tutor_pool)
    state.tutor_graph = agent.build(state.tutor_gateway, state.pool, state.content, saver)
