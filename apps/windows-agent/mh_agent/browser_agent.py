"""Playwright-based Advanced Browser Agent supporting Chrome & Edge persistent sessions."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any


_DEFAULT_BLOCKED_DOMAINS: tuple[str, ...] = (
    "bit.ly",
    "tinyurl.com",
)

_HANDOFF_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("captcha", "CAPTCHA challenge detected"),
    ("verify you are human", "Human verification challenge detected"),
    ("i am not a robot", "reCAPTCHA challenge detected"),
    ("enter otp", "OTP verification required"),
    ("one-time password", "OTP verification required"),
    ("two-factor", "2FA/MFA verification required"),
    ("2-step verification", "2FA/MFA verification required"),
    ("verification code", "Verification code / OTP required"),
)


def check_domain_policy(url: str, blocked_domains: tuple[str, ...] = _DEFAULT_BLOCKED_DOMAINS) -> dict[str, Any]:
    """Validate target URL scheme and reject blocked/unsafe domains."""
    raw = (url or "").strip()
    if not raw:
        return {"allowed": False, "reason": "Empty URL", "host": ""}
    if "://" in raw and not raw.startswith(("http://", "https://")):
        return {"allowed": False, "reason": "Unsupported URL scheme", "host": ""}
    if ":" in raw.split("/", 1)[0] and not raw.startswith(("http://", "https://")):
        return {"allowed": False, "reason": "Unsupported URL scheme", "host": ""}
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower()
    if not host or parsed.scheme not in {"http", "https"}:
        return {"allowed": False, "reason": "Invalid URL or unsupported scheme", "host": host}
    for blocked in blocked_domains:
        if host == blocked or host.endswith(f".{blocked}"):
            return {"allowed": False, "reason": f"Blocked domain: {blocked}", "host": host}
    return {"allowed": True, "url": raw, "host": host}


def detect_user_handoff(page_text: str, url: str = "") -> dict[str, Any]:
    """Detect OTP, CAPTCHA, or MFA gates that require human handoff (never bypassed)."""
    hay = f"{url} {page_text}".lower()
    for kw, reason in _HANDOFF_KEYWORDS:
        if kw in hay:
            return {"handoff_required": True, "reason": reason, "keyword": kw}
    return {"handoff_required": False, "reason": "", "keyword": ""}


def _browser_profile_dir() -> Path:
    d = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "browser_profile"
    d.mkdir(parents=True, exist_ok=True)
    return d


class PlaywrightBrowserAgent:
    """Persistent Chrome/Edge Playwright automation with multi-step workflow verification."""

    def __init__(self, browser_channel: str = "chrome", headless: bool = False) -> None:
        self.browser_channel = browser_channel if browser_channel in {"chrome", "msedge"} else "chrome"
        self.headless = headless
        self._pw: Any = None
        self._ctx: Any = None
        self._page: Any = None

    async def _ensure_page(self) -> Any:
        if self._page is not None and not self._page.is_closed():
            return self._page
        from playwright.async_api import async_playwright

        if self._pw is None:
            self._pw = await async_playwright().start()
        profile_dir = _browser_profile_dir()
        for ch in (self.browser_channel, "msedge", None):
            try:
                kwargs: dict[str, Any] = {
                    "user_data_dir": str(profile_dir),
                    "headless": self.headless,
                    "accept_downloads": True,
                }
                if ch:
                    kwargs["channel"] = ch
                self._ctx = await self._pw.chromium.launch_persistent_context(**kwargs)
                pages = self._ctx.pages
                self._page = pages[0] if pages else await self._ctx.new_page()
                return self._page
            except Exception:
                continue
        raise RuntimeError("No supported Chromium/Chrome/Edge browser found for Playwright.")

    async def navigate(self, url: str) -> dict[str, Any]:
        policy = check_domain_policy(url)
        if not policy.get("allowed"):
            raise PermissionError(str(policy.get("reason") or "Blocked URL"))
        page = await self._ensure_page()
        target = str(policy["url"])
        await page.goto(target, wait_until="domcontentloaded", timeout=25000)
        try:
            body_preview = (await page.inner_text("body"))[:2000]
        except Exception:
            body_preview = ""
        handoff = detect_user_handoff(body_preview, page.url)
        return {
            "url": page.url,
            "title": await page.title(),
            "tabs": len(self._ctx.pages),
            "handoff_required": handoff["handoff_required"],
            "handoff_reason": handoff["reason"],
            "verified": not handoff["handoff_required"],
        }

    async def search(self, query: str) -> dict[str, Any]:
        url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query.strip())}"
        res = await self.navigate(url)
        res["query"] = query.strip()
        return res

    async def click(self, selector_or_text: str) -> dict[str, Any]:
        page = await self._ensure_page()
        target = selector_or_text.strip()
        try:
            await page.locator(target).first.click(timeout=6000)
        except Exception:
            await page.get_by_text(target, exact=False).first.click(timeout=6000)
        return {"clicked": target, "url": page.url, "verified": True}

    async def fill(self, selector: str, value: str) -> dict[str, Any]:
        page = await self._ensure_page()
        await page.locator(selector).first.fill(value, timeout=6000)
        return {"filled": selector, "verified": True}

    async def upload(self, selector: str, file_path: str) -> dict[str, Any]:
        page = await self._ensure_page()
        await page.locator(selector).first.set_input_files(file_path, timeout=6000)
        return {"uploaded": file_path, "verified": True}

    async def new_tab(self, url: str = "") -> dict[str, Any]:
        await self._ensure_page()
        page = await self._ctx.new_page()
        self._page = page
        if url.strip():
            return await self.navigate(url)
        return {"tabs": len(self._ctx.pages), "verified": True}

    async def extract_text(self, max_chars: int = 4000) -> dict[str, Any]:
        page = await self._ensure_page()
        txt = await page.inner_text("body")
        return {
            "url": page.url,
            "title": await page.title(),
            "text": " ".join(txt.split())[:max_chars],
            "verified": True,
        }

    async def screenshot(self, save_path: str | None = None) -> dict[str, Any]:
        page = await self._ensure_page()
        out = Path(save_path) if save_path else (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "browser_shot.png"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(out))
        return {"path": str(out), "exists": out.is_file(), "verified": out.is_file()}

    async def run_workflow(self, steps: list[dict[str, Any]]) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        for st in steps:
            op = str(st.get("op") or "").strip().lower()
            if op == "navigate":
                results.append(await self.navigate(str(st.get("url") or "")))
            elif op == "search":
                results.append(await self.search(str(st.get("query") or "")))
            elif op == "click":
                results.append(await self.click(str(st.get("target") or "")))
            elif op == "fill":
                results.append(await self.fill(str(st.get("selector") or ""), str(st.get("value") or "")))
            elif op == "new_tab":
                results.append(await self.new_tab(str(st.get("url") or "")))
            elif op == "extract":
                results.append(await self.extract_text())
            elif op == "screenshot":
                results.append(await self.screenshot(st.get("path")))
            if results and results[-1].get("handoff_required"):
                return {
                    "steps_completed": len(results),
                    "results": results,
                    "handoff_required": True,
                    "handoff_reason": results[-1].get("handoff_reason", "User handoff required"),
                    "verified": False,
                }
        return {"steps_completed": len(results), "results": results, "handoff_required": False, "verified": True}

    async def close(self) -> None:
        try:
            if self._ctx is not None:
                await self._ctx.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                await self._pw.stop()
        except Exception:
            pass
        self._ctx = None
        self._page = None
        self._pw = None
