"""Application lifespan management with PostgreSQL LISTEN/NOTIFY and NATS."""

import asyncio
from contextlib import asynccontextmanager
from typing import Annotated

import asyncpg
import nats
from fastapi import Depends, FastAPI
from tortoise import Tortoise

from app.config import settings


# Global NATS connection
nc: nats.NATS | None = None


async def get_nats() -> nats.NATS:
    """Dependency to get NATS connection."""
    if nc is None:
        raise RuntimeError("NATS connection not initialized")
    if not nc.is_connected:
        raise RuntimeError("NATS connection is not active")
    return nc

# PostgreSQL listener connection
pg_listener_conn: asyncpg.Connection | None = None
pg_listener_task: asyncio.Task | None = None


async def handle_test_update(connection, pid, channel, payload):
    """Handle NOTIFY - publish to NATS."""
    global nc
    print(f"[DEBUG] Received NOTIFY: test_id={payload}")
    if nc:
        try:
            await nc.publish("test.updates", payload.encode())
            print(f"[DEBUG] Published to NATS: test_id={payload}")
        except Exception as e:
            print(f"[ERROR] Failed to publish to NATS: {e}")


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
    global pg_listener_task, nc

    # Startup
    await Tortoise.init(config=settings.TORTOISE_ORM)

    try:
        await Tortoise.generate_schemas(safe=True)
    except Exception as e:
        print(f"Schema generation warning: {e}")

    # Ensure video directory exists
    settings.VIDEO_DIR.mkdir(parents=True, exist_ok=True)

    # Connect to NATS
    nc = await nats.connect(settings.NATS_URL)
    print(f"[DEBUG] Connected to NATS at {settings.NATS_URL}")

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

    if nc:
        await nc.close()

    await Tortoise.close_connections()
