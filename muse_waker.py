#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["websockets>=13"]
# ///
"""POC: wake a sleeping Muse VM by loading its conversation page and reloading once.

It opens Google Chrome on a dedicated profile directory, loads the URL, reloads
once, prints a timestamp for each step and quits Chrome. It types nothing, sends
no Muse message and handles no credentials: the login is done by hand, once, with
`--login`, and the cookie stays in the profile directory.

It imports nothing from AgentCoop and does not talk to the gateway.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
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


def targets(port: int) -> list[dict] | None:
    """Chrome's open tabs, or None when nothing answers on the debugging port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError):
        return None


def launch(profile: Path, port: int, url: str) -> subprocess.Popen:
    profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [
            CHROME,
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

    def __init__(self, ws) -> None:
        self.ws = ws
        self.next_id = 0

    async def call(self, method: str, **params) -> dict:
        self.next_id += 1
        await self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params}))
        while True:
            reply = json.loads(await self.ws.recv())
            if reply.get("id") == self.next_id:
                return reply.get("result", {})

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


async def wake(ws_url: str, url: str, dwell: float, load_timeout: float) -> int:
    import websockets

    async with websockets.connect(ws_url, max_size=None) as ws:
        page = Page(ws)
        await page.call("Page.bringToFront")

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
                "run with --login and sign in again. Nothing was reloaded.",
                file=sys.stderr,
            )
            return 2
        await asyncio.sleep(dwell)

        await page.call("Page.reload")
        # Give the navigation a moment to start, so the old document's
        # readyState is not read as the new one's.
        await asyncio.sleep(1)
        if not await page.wait_loaded(load_timeout):
            print(f"[ERROR] the reload did not finish in {load_timeout:.0f}s", file=sys.stderr)
            return 3
        landed = await page.evaluate("location.href")
        stamp("reloaded", f"url={landed}")
        if not same_page(url, landed):
            print(f"[ERROR] after the reload the page is {landed}, not {url}", file=sys.stderr)
            return 2
        await asyncio.sleep(dwell)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="the Muse conversation page of the agent to wake")
    parser.add_argument(
        "--login",
        action="store_true",
        help="open the page and wait: sign in by hand, then quit that Chrome window (Cmd-Q)",
    )
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--port", type=int, default=9333, help="local DevTools port")
    parser.add_argument(
        "--dwell",
        type=float,
        default=20,
        help="seconds to keep the page open after the load and again after the reload",
    )
    parser.add_argument("--load-timeout", type=float, default=60)
    args = parser.parse_args()

    if targets(args.port) is not None:
        print(
            f"[ERROR] something already answers on port {args.port}. A Chrome from an "
            "earlier run may still be open: quit it, or pass another --port.",
            file=sys.stderr,
        )
        return 1

    chrome = launch(args.profile, args.port, args.url)
    stamp("launched", f"profile={args.profile}")

    if args.login:
        print("Sign in, check that the conversation page shows, then quit this Chrome (Cmd-Q).")
        chrome.wait()
        stamp("exit", "login window closed")
        return 0

    try:
        target = wait_for_page(args.port, timeout=30)
        if target is None:
            print("[ERROR] Chrome did not open a tab within 30s", file=sys.stderr)
            return 3
        code = asyncio.run(
            wake(target["webSocketDebuggerUrl"], args.url, args.dwell, args.load_timeout)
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
