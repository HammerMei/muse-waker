#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["websockets>=13"]
# ///
"""Wake a sleeping Muse VM by loading its conversation page once.

It opens Chrome or Chromium on a dedicated profile directory, loads the URL, keeps the
page open for a while, prints a timestamp for each step and quits Chrome. It types
nothing, sends no Muse message and handles no credentials: the login is done by
hand, once, with `--login`, and the cookie stays in the profile directory.

It runs on macOS and Linux. It imports nothing from AgentCoop and does not talk to
the gateway.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

MAC_BROWSERS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)
PATH_BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
DEFAULT_PROFILE = Path.home() / ".muse-waker" / "chrome-profile"


def stamp(step: str, detail: str = "") -> None:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    print(f"{now} {step}{' ' + detail if detail else ''}", flush=True)


def same_page(wanted: str, landed: str) -> bool:
    """True when `landed` is the page that was asked for.

    Query and fragment are ignored. A different host or path means the site sent
    the browser somewhere else, which is what an expired login looks like.
    """
    a, b = urlsplit(wanted), urlsplit(landed)
    return (a.scheme, a.netloc.lower(), a.path.rstrip("/")) == (
        b.scheme,
        b.netloc.lower(),
        b.path.rstrip("/"),
    )


def find_browser(named: str | None = None) -> str | None:
    """The browser to run: the one named, or the first installed one this knows of."""
    if named is not None:
        return shutil.which(named)
    for path in MAC_BROWSERS:
        if Path(path).is_file():
            return path
    for name in PATH_BROWSERS:
        if found := shutil.which(name):
            return found
    return None


def free_port() -> int:
    """A local port nothing listens on now, so two runs at once do not share one."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def targets(port: int) -> list[dict] | None:
    """Chrome's open tabs, or None when nothing answers on the debugging port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError):
        return None


def launch(
    browser: str, profile: Path, port: int, url: str, headless: bool = False
) -> subprocess.Popen:
    profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [
            browser,
            *(["--headless=new"] if headless else []),
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_for_page(port: int, timeout: float) -> dict | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for target in targets(port) or []:
            if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                return target
        time.sleep(0.5)
    return None


class Page:
    """One tab, driven over the Chrome DevTools Protocol."""

    def __init__(self, ws, on_event=None) -> None:
        self.ws = ws
        self.next_id = 0
        self.on_event = on_event

    async def call(self, method: str, **params) -> dict:
        self.next_id += 1
        await self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params}))
        while True:
            reply = json.loads(await self.ws.recv())
            if reply.get("id") == self.next_id:
                return reply.get("result", {})
            if self.on_event and "method" in reply:
                self.on_event(reply)

    async def idle(self, seconds: float) -> None:
        """Keep the page open, passing on whatever events arrive meanwhile."""
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            try:
                message = json.loads(await asyncio.wait_for(self.ws.recv(), left))
            except TimeoutError:
                return
            if self.on_event and "method" in message:
                self.on_event(message)

    async def evaluate(self, expression: str) -> str:
        result = await self.call("Runtime.evaluate", expression=expression, returnByValue=True)
        return str(result.get("result", {}).get("value", ""))

    async def wait_loaded(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            # A new tab is a finished about:blank before it starts navigating.
            state = await self.evaluate("location.href + ' ' + document.readyState")
            if state.endswith(" complete") and not state.startswith("about:blank"):
                return True
            await asyncio.sleep(0.5)
        return False


def print_request(event: dict) -> None:
    """One line per request the page makes. The query string is left out: it can carry tokens."""
    params = event.get("params", {})
    if event["method"] == "Network.requestWillBeSent":
        method, url = params["request"]["method"], params["request"]["url"]
    elif event["method"] == "Network.webSocketCreated":
        method, url = "WEBSOCKET", params["url"]
    else:
        return
    if url.startswith(("data:", "blob:")):
        return
    stamp("request", f"{method} {url.split('?', 1)[0].split('#', 1)[0]}")


async def wake(ws_url: str, url: str, dwell: float, load_timeout: float, trace: bool) -> int:
    import websockets

    async with websockets.connect(ws_url, max_size=None) as ws:
        page = Page(ws, on_event=print_request if trace else None)
        await page.call("Page.bringToFront")
        if trace:
            await page.call("Network.enable")
        await page.call("Page.navigate", url=url)

        if not await page.wait_loaded(load_timeout):
            print(
                f"[ERROR] the page did not finish loading in {load_timeout:.0f}s", file=sys.stderr
            )
            return 3
        landed = await page.evaluate("location.href")
        stamp("loaded", f"url={landed} title={await page.evaluate('document.title')!r}")
        if not same_page(url, landed):
            print(
                f"[ERROR] landed on {landed}, not {url}. The login has probably expired: "
                "run with --login and sign in again.",
                file=sys.stderr,
            )
            return 2
        await page.idle(dwell)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="the Muse conversation page of the agent to wake")
    parser.add_argument(
        "--login",
        action="store_true",
        help="open the page and wait: sign in by hand, then quit that browser",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="load the page without showing a window",
    )
    parser.add_argument(
        "--trace",
        action="store_true",
        help="print every request the page makes: time, method and URL without its query",
    )
    parser.add_argument(
        "--profile",
        type=Path,
        default=DEFAULT_PROFILE,
        help=f"the browser profile directory that holds the login (default {DEFAULT_PROFILE}); "
        "one per Muse account",
    )
    parser.add_argument(
        "--chrome",
        metavar="PATH",
        help="the Chrome or Chromium to run (default: the first one found)",
    )
    parser.add_argument("--port", type=int, help="local DevTools port (default: one that is free)")
    parser.add_argument(
        "--dwell",
        type=float,
        default=20,
        help="seconds to keep the page open after it has loaded",
    )
    parser.add_argument("--load-timeout", type=float, default=60)
    args = parser.parse_args()
    if args.login and args.headless:
        parser.error("--login needs a window to sign in with; drop --headless")

    browser = find_browser(args.chrome)
    if browser is None:
        print(
            f"[ERROR] {args.chrome} is not a program that can be run."
            if args.chrome
            else "[ERROR] found no Chrome or Chromium. Install one, or name it with --chrome.",
            file=sys.stderr,
        )
        return 1
    if args.port is None:
        args.port = free_port()
    elif targets(args.port) is not None:
        print(
            f"[ERROR] something already answers on port {args.port}. A Chrome from an "
            "earlier run may still be open: quit it, or pass another --port.",
            file=sys.stderr,
        )
        return 1

    # A wake run starts on a blank tab and navigates from there, so that the
    # trace sees the first request.
    first_page = args.url if args.login else "about:blank"
    chrome = launch(browser, args.profile, args.port, first_page, headless=args.headless)
    stamp("launched", f"profile={args.profile}{' headless' if args.headless else ''}")

    if args.login:
        print("Sign in, check that the conversation page shows, then quit this browser.")
        chrome.wait()
        stamp("exit", "login window closed")
        return 0

    try:
        target = wait_for_page(args.port, timeout=30)
        if target is None:
            print("[ERROR] Chrome did not open a tab within 30s", file=sys.stderr)
            return 3
        code = asyncio.run(
            wake(
                target["webSocketDebuggerUrl"],
                args.url,
                args.dwell,
                args.load_timeout,
                args.trace,
            )
        )
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            chrome.kill()
    stamp("exit", f"code={code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
