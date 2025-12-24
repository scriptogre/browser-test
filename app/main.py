"""FastAPI application with routes and SSE."""

import asyncio

from typing import Annotated

from fastapi import Depends, FastAPI, Request, Form, BackgroundTasks
from fastapi.responses import RedirectResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from jinja2_fragments.fastapi import Jinja2Blocks
from nats import NATS

from app.config import settings
from app.lifespan import lifespan, get_nats, notify_test_update
from app.models import TestRun, BrowserResult
from app.services.browser import run_browser_tests


app = FastAPI(title="Browser Tester", lifespan=lifespan)
templates = Jinja2Blocks(directory=str(settings.TEMPLATES_DIR))

# Browser configurations
BROWSERS = [
    {"name": "chrome", "label": "Chrome", "icon": "chrome"},
    {"name": "firefox", "label": "Firefox", "icon": "firefox"},
    {"name": "webkit", "label": "Safari", "icon": "safari"},
    {"name": "chrome-iphone", "label": "iPhone 14", "icon": "iphone"},
    {"name": "chrome-pixel", "label": "Pixel 7", "icon": "android"},
]


@app.get("/")
async def index(request: Request):
    """Landing page with URL input."""
    return templates.TemplateResponse(request, "index.html", {"browsers": BROWSERS})


@app.post("/test")
async def create_test(
    request: Request,
    background_tasks: BackgroundTasks,
    url: str = Form(...),
):
    """Start a new browser test."""
    # Normalize URL
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"

    # Create test run
    test_run = await TestRun.create(url=url, status="pending")

    # Create browser result entries
    for i, browser in enumerate(BROWSERS):
        await BrowserResult.create(
            test_run=test_run,
            browser=browser["name"],
            status="pending",
            order=i,
        )

    # Start browser tests in background
    background_tasks.add_task(run_browser_tests, test_run.id)

    # Redirect to results page
    return RedirectResponse(f"/test/{test_run.id}", status_code=303)


@app.get("/test/{test_id}")
async def test_results(request: Request, test_id: int):
    """View test results."""
    test = await TestRun.get_or_none(id=test_id)
    if not test:
        return RedirectResponse("/", status_code=302)

    results = await BrowserResult.filter(test_run=test).order_by("order")

    return templates.TemplateResponse(
        request,
        "results.html",
        {"test": test, "results": results, "browsers": BROWSERS},
    )


@app.get("/stream")
async def global_updates_sse(
    request: Request,
    nc: Annotated[NATS, Depends(get_nats)]
):
    """Global SSE endpoint for all test updates."""
    async def event_stream():
        print(f"[DEBUG] SSE client connecting, nc={nc}")

        # Subscribe to NATS
        sub = await nc.subscribe("test.updates")
        print("[DEBUG] SSE client subscribed to NATS")

        # Send initial connection confirmation
        yield ": connected\n\n"

        try:
            async for msg in sub.messages:
                try:
                    test_id = int(msg.data.decode())
                    print(f"[DEBUG] SSE received NATS message: test_id={test_id}")

                    # Fetch updated data
                    test = await TestRun.get_or_none(id=test_id)
                    if not test:
                        print(f"[DEBUG] Test {test_id} not found, skipping")
                        continue

                    results = await BrowserResult.filter(test_run_id=test_id).order_by("order")

                    # Render only the content block
                    response = templates.TemplateResponse(
                        request,
                        "results.html",
                        {"test": test, "results": results, "browsers": BROWSERS},
                        block_name="content"
                    )
                    html = response.body.decode("utf-8")

                    # Send as SSE message
                    for line in html.split("\n"):
                        yield f"data: {line}\n"
                    yield "\n"

                    print(f"[DEBUG] Sent SSE update for test {test_id}")

                except Exception as e:
                    print(f"[ERROR] SSE stream error: {e}")
                    import traceback
                    traceback.print_exc()
                    continue

        except asyncio.CancelledError:
            pass
        finally:
            await sub.unsubscribe()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@app.get("/recordings/{filename:path}")
async def serve_recording(filename: str):
    """Serve video recordings."""
    file_path = settings.VIDEO_DIR / filename
    if not file_path.exists():
        return RedirectResponse("/", status_code=302)
    return FileResponse(file_path, media_type="video/webm")
