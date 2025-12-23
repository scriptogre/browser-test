"""FastAPI application with routes and SSE."""

import asyncio

from fastapi import FastAPI, Request, Form, BackgroundTasks
from fastapi.responses import RedirectResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from jinja2_fragments.fastapi import Jinja2Blocks

from app.config import settings
from app.lifespan import lifespan, test_subscribers, notify_test_update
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


@app.get("/test/{test_id}/stream")
async def test_updates_sse(request: Request, test_id: int):
    """SSE endpoint for real-time test updates."""
    test = await TestRun.get_or_none(id=test_id)
    if not test:
        return StreamingResponse(
            iter([]),
            media_type="text/event-stream",
        )

    async def event_stream():
        queue: asyncio.Queue = asyncio.Queue()

        # Register subscriber
        if test_id not in test_subscribers:
            test_subscribers[test_id] = []
        test_subscribers[test_id].append(queue)

        try:
            while True:
                await queue.get()

                # Fetch updated data
                test = await TestRun.get(id=test_id)
                results = await BrowserResult.filter(test_run_id=test_id).order_by("order")

                # Render content block
                response = templates.TemplateResponse(
                    request,
                    "results.html",
                    {"test": test, "results": results, "browsers": BROWSERS},
                    block_name="content",
                )

                # Format as SSE
                html = response.body.decode("utf-8")
                lines = html.split("\n")
                sse_data = "\n".join(f"data: {line}" for line in lines)

                yield f"event: test-update\n{sse_data}\n\n"

                # Stop streaming if test is complete
                if test.status in ("completed", "failed"):
                    break

        except asyncio.CancelledError:
            pass
        finally:
            # Unregister subscriber
            if test_id in test_subscribers:
                try:
                    test_subscribers[test_id].remove(queue)
                    if not test_subscribers[test_id]:
                        del test_subscribers[test_id]
                except ValueError:
                    pass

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
