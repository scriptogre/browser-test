"""Playwright browser controller with heuristic-based exploration."""

import asyncio
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright, Page, Browser, BrowserContext

from app.config import settings
from app.models import TestRun, BrowserResult
from app.lifespan import notify_test_update


# Browser configurations
BROWSER_CONFIGS = {
    "chrome": {
        "browser": "chromium",
        "viewport": {"width": 1920, "height": 1080},
        "device": None,
    },
    "firefox": {
        "browser": "firefox",
        "viewport": {"width": 1920, "height": 1080},
        "device": None,
    },
    "webkit": {
        "browser": "webkit",
        "viewport": {"width": 1920, "height": 1080},
        "device": None,
    },
    "chrome-iphone": {
        "browser": "chromium",
        "viewport": {"width": 390, "height": 844},
        "device": "iPhone 14",
    },
    "chrome-pixel": {
        "browser": "chromium",
        "viewport": {"width": 412, "height": 915},
        "device": "Pixel 7",
    },
}

# Words to avoid clicking
AVOID_WORDS = {"logout", "log out", "sign out", "delete", "remove", "cancel", "close"}


def get_domain(url: str) -> str:
    """Extract domain from URL."""
    try:
        parsed = urlparse(url)
        return parsed.netloc.lower()
    except:
        return ""


def is_same_domain(base_url: str, target_url: str) -> bool:
    """Check if target URL is on the same domain as base URL."""
    if not target_url:
        return True  # Relative links are same domain

    # Skip non-http protocols
    if target_url.startswith(("mailto:", "tel:", "javascript:", "#")):
        return False

    base_domain = get_domain(base_url)
    target_domain = get_domain(target_url)

    # If target has no domain, it's a relative link (same domain)
    if not target_domain:
        return True

    return base_domain == target_domain


async def highlight_element(page: Page, selector: str):
    """Add visual highlight to element before clicking."""
    await page.evaluate(f"""
        (selector) => {{
            const element = document.querySelector(selector);
            if (element) {{
                element.style.outline = '3px solid #ff4444';
                element.style.outlineOffset = '2px';
                element.style.backgroundColor = 'rgba(255, 68, 68, 0.1)';
                element.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
            }}
        }}
    """, selector)


async def remove_highlight(page: Page, selector: str):
    """Remove visual highlight from element."""
    await page.evaluate(f"""
        (selector) => {{
            const element = document.querySelector(selector);
            if (element) {{
                element.style.outline = '';
                element.style.outlineOffset = '';
                element.style.backgroundColor = '';
            }}
        }}
    """, selector)


async def get_interactive_elements(page: Page) -> list[dict]:
    """Get all interactive elements with their properties."""
    elements = await page.evaluate("""
        () => {
            const selector = 'button, a[href], input:not([type="hidden"]), select, textarea, [tabindex]:not([tabindex="-1"]), [role="button"], [role="link"]';
            const elements = Array.from(document.querySelectorAll(selector));

            return elements
                .filter(el => {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    return style.display !== 'none' &&
                           style.visibility !== 'hidden' &&
                           style.opacity !== '0' &&
                           rect.width > 0 &&
                           rect.height > 0 &&
                           !el.disabled;
                })
                .map((el, index) => ({
                    index,
                    tag: el.tagName.toLowerCase(),
                    text: (el.textContent || el.value || el.placeholder || '').trim().substring(0, 100),
                    href: el.href || null,
                    type: el.type || null,
                    role: el.getAttribute('role'),
                    ariaLabel: el.getAttribute('aria-label'),
                    id: el.id || null,
                    className: el.className || null,
                }));
        }
    """)
    return elements


def score_element(element: dict, base_url: str) -> int:
    """Score an element for priority (higher = more likely to click)."""
    text = (element.get("text") or "").lower()
    tag = element.get("tag", "")
    href = element.get("href") or ""
    aria_label = (element.get("ariaLabel") or "").lower()

    # Combine text sources
    full_text = f"{text} {aria_label}"

    # Negative scores (avoid these)
    if any(word in full_text for word in AVOID_WORDS):
        return -100

    # Skip external links and non-http protocols
    if href.startswith(("mailto:", "tel:", "javascript:", "#")):
        return -50

    # Skip links to external domains
    if href and not is_same_domain(base_url, href):
        return -100

    # Positive scores
    score = 1

    # Prefer navigation elements
    if tag == "nav" or element.get("role") == "navigation":
        score += 5

    # Prefer links and buttons
    if tag == "a" and href:
        score += 3
    if tag == "button":
        score += 2

    # Prefer action words
    action_words = {"submit", "next", "continue", "view", "see", "more", "learn", "explore"}
    if any(word in full_text for word in action_words):
        score += 4

    # Prefer elements with text content
    if text:
        score += 1

    return score


async def run_single_browser(test_run_id: int, browser_name: str, url: str):
    """Run test in a single browser configuration."""
    config = BROWSER_CONFIGS[browser_name]
    result = await BrowserResult.get(test_run_id=test_run_id, browser=browser_name)

    # Update status to running
    result.status = "running"
    await result.save()
    await notify_test_update(test_run_id)

    start_time = time.time()
    clicks = 0
    video_filename = f"{test_run_id}_{browser_name}.webm"
    video_path = settings.VIDEO_DIR / video_filename

    try:
        async with async_playwright() as p:
            # Launch browser
            browser_type = getattr(p, config["browser"])
            browser: Browser = await browser_type.launch(headless=True)

            # Create context with video recording
            context_options = {
                "viewport": config["viewport"],
                "record_video_dir": str(settings.VIDEO_DIR),
                "record_video_size": config["viewport"],
            }

            # Apply device emulation if specified
            if config["device"]:
                device = p.devices.get(config["device"], {})
                context_options.update(device)
                context_options["viewport"] = config["viewport"]

            context: BrowserContext = await browser.new_context(**context_options)
            page: Page = await context.new_page()

            # Navigate to URL
            try:
                await page.goto(url, wait_until="networkidle", timeout=30000)
                await page.wait_for_timeout(2000)  # Let page settle (increased for better recording)
            except Exception as e:
                result.error = f"Failed to load page: {str(e)}"
                result.status = "failed"
                await result.save()
                await notify_test_update(test_run_id)
                await context.close()
                await browser.close()
                return

            # Track visited URLs to avoid loops
            visited_urls = {page.url}
            clicked_elements = set()
            base_url = page.url  # Store initial URL for domain checking

            # Perform clicks
            for i in range(settings.MAX_CLICKS):
                try:
                    # Get interactive elements
                    elements = await get_interactive_elements(page)

                    # Score and sort elements
                    scored = [(e, score_element(e, base_url)) for e in elements]
                    scored = [(e, s) for e, s in scored if s > 0]
                    scored.sort(key=lambda x: x[1], reverse=True)

                    # Find element to click
                    clicked = False
                    for element, _ in scored:
                        element_key = f"{element['tag']}:{element['text'][:30]}:{element.get('href', '')[:50]}"
                        if element_key in clicked_elements:
                            continue

                        # Try to click the element
                        try:
                            selector = f"{element['tag']}"
                            if element.get("id"):
                                selector = f"#{element['id']}"
                            elif element.get("text"):
                                selector = f"{element['tag']}:has-text(\"{element['text'][:50]}\")"

                            locator = page.locator(selector).first
                            if await locator.count() > 0:
                                # Highlight element before clicking
                                try:
                                    await highlight_element(page, selector)
                                    await page.wait_for_timeout(800)  # Show highlight for 800ms
                                except:
                                    pass

                                # Click the element
                                await locator.click(timeout=settings.CLICK_TIMEOUT)
                                clicked_elements.add(element_key)
                                clicks += 1
                                clicked = True

                                # Wait for page to stabilize after click
                                try:
                                    await page.wait_for_load_state("networkidle", timeout=3000)
                                except:
                                    pass  # Continue even if network doesn't idle

                                # Wait for navigation or content change (increased for better recording)
                                await page.wait_for_timeout(2000)

                                # Check if we navigated
                                current_url = page.url
                                if current_url not in visited_urls:
                                    visited_urls.add(current_url)

                                # Update progress
                                result.clicks_performed = clicks
                                await result.save()
                                await notify_test_update(test_run_id)

                                break
                        except Exception:
                            continue

                    if not clicked:
                        # No more elements to click
                        break

                except Exception as e:
                    # Continue on individual click errors
                    continue

            # Close context and browser
            await context.close()
            await browser.close()

            # Find the recorded video file (Playwright names it automatically)
            video_files = list(settings.VIDEO_DIR.glob(f"*.webm"))
            latest_video = max(video_files, key=lambda f: f.stat().st_mtime, default=None)

            if latest_video and latest_video.name != video_filename:
                # Rename to our format
                latest_video.rename(video_path)

            # Update result
            result.status = "completed"
            result.duration_ms = int((time.time() - start_time) * 1000)
            result.video_path = video_filename if video_path.exists() else None
            result.clicks_performed = clicks
            await result.save()
            await notify_test_update(test_run_id)

    except Exception as e:
        result.status = "failed"
        result.error = str(e)
        result.duration_ms = int((time.time() - start_time) * 1000)
        await result.save()
        await notify_test_update(test_run_id)


async def run_browser_tests(test_run_id: int):
    """Run all browser tests sequentially."""
    test_run = await TestRun.get(id=test_run_id)
    test_run.status = "running"
    await test_run.save()
    await notify_test_update(test_run_id)

    # Run each browser sequentially
    for browser_name in BROWSER_CONFIGS.keys():
        await run_single_browser(test_run_id, browser_name, test_run.url)

    # Update test run status
    results = await BrowserResult.filter(test_run_id=test_run_id)
    failed_count = sum(1 for r in results if r.status == "failed")

    test_run.status = "failed" if failed_count == len(results) else "completed"
    await test_run.save()
    await notify_test_update(test_run_id)
