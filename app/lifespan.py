"""Application lifespan management with PostgreSQL LISTEN/NOTIFY."""

import asyncio
from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI
from tortoise import Tortoise

from app.config import settings


# Global state for SSE subscribers
test_subscribers: dict[int, list[asyncio.Queue]] = {}

# PostgreSQL listener connection
pg_listener_conn: asyncpg.Connection | None = None
pg_listener_task: asyncio.Task | None = None


async def handle_test_update(connection, pid, channel, payload):
    """Handle NOTIFY - push to SSE subscribers."""
    try:
        test_id = int(payload)
        if test_id in test_subscribers:
            for queue in test_subscribers[test_id]:
                try:
                    await queue.put(True)
                except Exception:
                    pass
    except (ValueError, TypeError):
        pass


async def pg_listener():
    """Background task to listen for PostgreSQL NOTIFY events."""
    global pg_listener_conn

    try:
        pg_listener_conn = await asyncpg.connect(settings.DATABASE_URL)
        await pg_listener_conn.add_listener("test_updates", handle_test_update)

        # Keep connection alive
        while True:
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        if pg_listener_conn:
            await pg_listener_conn.close()
    except Exception as e:
        print(f"[ERROR] PG Listener failed: {e}")


async def notify_test_update(test_id: int):
    """Trigger a NOTIFY to update SSE subscribers."""
    conn = Tortoise.get_connection("default")
    await conn.execute_query(f"NOTIFY test_updates, '{test_id}'")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup and shutdown."""
    global pg_listener_task

    # Startup
    await Tortoise.init(config=settings.TORTOISE_ORM)

    try:
        await Tortoise.generate_schemas(safe=True)
    except Exception as e:
        print(f"Schema generation warning: {e}")

    # Ensure video directory exists
    settings.VIDEO_DIR.mkdir(parents=True, exist_ok=True)

    # Start PostgreSQL listener
    pg_listener_task = asyncio.create_task(pg_listener())

    yield

    # Shutdown
    if pg_listener_task:
        pg_listener_task.cancel()
        try:
            await pg_listener_task
        except asyncio.CancelledError:
            pass

    await Tortoise.close_connections()
