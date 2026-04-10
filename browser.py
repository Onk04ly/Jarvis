"""
JARVIS Browser — Playwright web browsing (Chromium, visible).
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from typing import Optional

try:
    from playwright.async_api import async_playwright, Browser, Page
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


@dataclass
class PageContent:
    url: str
    title: str
    text: str
    error: str = ""


@dataclass
class ResearchResult:
    topic: str
    summary: str
    sources: list[str] = field(default_factory=list)


class JarvisBrowser:
    def __init__(self):
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._page: Optional[Page] = None

    async def _ensure_browser(self):
        if not HAS_PLAYWRIGHT:
            raise RuntimeError("Playwright not installed. Run: playwright install chromium")
        if self._browser is None:
            self._playwright = await async_playwright().start()
            try:
                # Use the real Chrome browser so it opens visibly in the user's Chrome
                self._browser = await self._playwright.chromium.launch(channel="chrome", headless=False)
            except Exception:
                # Fallback to bundled Chromium if Chrome is not found
                self._browser = await self._playwright.chromium.launch(headless=False)
        if self._page is None or self._page.is_closed():
            self._page = await self._browser.new_page()
            await self._page.set_extra_http_headers({"User-Agent": USER_AGENT})

    async def search(self, query: str) -> list[SearchResult]:
        await self._ensure_browser()
        try:
            url = f"https://html.duckduckgo.com/html/?q={query.replace(' ', '+')}"
            await self._page.goto(url, timeout=15000)
            results = await self._page.evaluate("""
                () => {
                    const items = document.querySelectorAll('.result');
                    return Array.from(items).slice(0, 5).map(el => ({
                        title: (el.querySelector('.result__title') || {}).innerText || '',
                        url: (el.querySelector('.result__url') || {}).innerText || '',
                        snippet: (el.querySelector('.result__snippet') || {}).innerText || ''
                    }));
                }
            """)
            return [SearchResult(**r) for r in results if r.get("title")]
        except Exception as e:
            return []

    async def visit(self, url: str) -> PageContent:
        await self._ensure_browser()
        try:
            await self._page.goto(url, timeout=20000, wait_until="domcontentloaded")
            title = await self._page.title()
            text = await self._page.evaluate("""
                () => {
                    const sel = 'nav,footer,header,[role=navigation],[role=banner],script,style,iframe,ads,.ad';
                    document.querySelectorAll(sel).forEach(el => el.remove());
                    const main = document.querySelector('main') || document.querySelector('article') || document.body;
                    return (main ? main.innerText : document.body.innerText).trim();
                }
            """)
            return PageContent(url=url, title=title, text=text[:5000])
        except Exception as e:
            return PageContent(url=url, title="", text="", error=str(e))

    async def screenshot(self, url: str, path: str | None = None) -> str:
        await self._ensure_browser()
        try:
            await self._page.goto(url, timeout=20000)
            out = path or "screenshot.png"
            await self._page.screenshot(path=out, full_page=True)
            return out
        except Exception as e:
            return ""

    async def research(self, topic: str) -> ResearchResult:
        results = await self.search(topic)
        sources = []
        texts = []
        for r in results[:3]:
            if r.url:
                page = await self.visit(r.url if r.url.startswith("http") else f"https://{r.url}")
                if page.text and not page.error:
                    texts.append(f"Source: {page.title}\n{page.text[:1500]}")
                    sources.append(page.url)
        summary = f"Research on: {topic}\n\n" + "\n\n---\n\n".join(texts) if texts else f"No results found for: {topic}"
        return ResearchResult(topic=topic, summary=summary, sources=sources)

    async def play_youtube(self, query: str) -> bool:
        """Search YouTube and auto-click the first non-ad video result."""
        import webbrowser
        import logging
        logger = logging.getLogger(__name__)
        search_url = f"https://www.youtube.com/results?search_query={query.replace(' ', '+')}"
        try:
            await self._ensure_browser()
            await self._page.goto(search_url, timeout=20000, wait_until="domcontentloaded")
            await self._page.wait_for_selector("ytd-video-renderer", timeout=10000)
            first_video = self._page.locator("ytd-video-renderer a#video-title").first
            href = await first_video.get_attribute("href")
            if href:
                video_url = f"https://www.youtube.com{href}" if href.startswith("/") else href
                logger.info(f"YouTube: opening {video_url}")
                webbrowser.open(video_url)
                return True
            # fallback: open search page
            webbrowser.open(search_url)
            return True
        except Exception as e:
            logger.error(f"YouTube Playwright error: {e} — falling back to webbrowser")
            try:
                webbrowser.open(search_url)
                return True
            except Exception:
                return False

    async def close(self):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._browser = None
        self._page = None
        self._playwright = None
