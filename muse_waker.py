#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["websockets>=13"]
# ///
"""Wake a sleeping Muse VM by loading its conversation page once.

It opens Chrome or Chromium on a dedicated profile directory, loads the URL, keeps the
page open for a while, prints a timestamp for each step and quits Chrome. It types
nothing and sends no Muse message. The login is done by hand, once, with `--login`,
and the cookie stays in the profile directory. `--export-cookies` writes that login
to a file, to move it to a machine with no display.

It runs on macOS and Linux.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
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
PORT_FILE = "DevToolsActivePort"  # the browser writes the port it chose here, in its profile
USAGE = 64  # a command line this cannot run; 2 means a login that has expired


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


# The title muse.ai gives a visitor who is not signed in. Its front page shows this without a
# redirect, so the address alone does not tell an expired login there.
SIGNED_OUT_TITLE = "Muse \u2014 Your Personal AI Agent from Meta"


def signed_out(title: str) -> bool:
    return title.strip() == SIGNED_OUT_TITLE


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


def targets(port: int) -> list[dict] | None:
    """Chrome's open tabs, or None when nothing answers on the debugging port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError):
        return None


def browser_call(port: int, method: str, **params) -> dict:
    """One DevTools call to the browser itself, not to a tab."""
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5) as r:
        ws_url = json.load(r)["webSocketDebuggerUrl"]

    async def call() -> dict:
        import websockets

        async with websockets.connect(ws_url, max_size=None) as ws:
            await ws.send(json.dumps({"id": 1, "method": method, "params": params}))
            while True:
                reply = json.loads(await ws.recv())
                if reply.get("id") == 1:
                    if "error" in reply:
                        raise RuntimeError(f"{method}: {reply['error'].get('message')}")
                    return reply.get("result", {})

    return asyncio.run(call())


def export_cookies(port: int, file: Path) -> int:
    """Write the profile's cookies, as the browser reports them, to a file only its owner reads."""
    cookies = browser_call(port, "Storage.getCookies")["cookies"]
    if cookies:
        handle = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w") as out:
            os.fchmod(handle, 0o600)  # a file that was already there keeps its old mode otherwise
            out.write(json.dumps(cookies, indent=1) + "\n")
    return len(cookies)


def read_cookies(file: Path) -> list[dict] | None:
    """The cookies in a file `--export-cookies` wrote, or None when it is not one."""
    try:
        cookies = json.loads(file.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(cookies, list) or not all(isinstance(c, dict) for c in cookies):
        return None
    return cookies


def import_cookies(port: int, cookies: list[dict]) -> int:
    """Hand the browser the cookies another profile exported."""
    browser_call(port, "Storage.setCookies", cookies=cookies)
    return len(cookies)


def quit_browser(chrome: subprocess.Popen, port: int) -> None:
    """Ask the browser to close, which writes its cookies to disk, and make sure it is gone."""
    try:
        browser_call(port, "Browser.close")
        chrome.wait(timeout=10)
    except Exception:  # noqa: BLE001 - whatever went wrong asking, the browser must not outlive this run
        chrome.terminate()
        try:
            chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            chrome.kill()


def keychain_flags(no_keychain: bool, platform: str = sys.platform) -> list[str]:
    """The browser flags that keep it away from the system's key store. The cookies are then
    encrypted with a key that is the same everywhere, and file permissions are what guard them."""
    if not no_keychain:
        return []
    return ["--use-mock-keychain"] if platform == "darwin" else ["--password-store=basic"]


def launch(
    browser: str, profile: Path, url: str, headless: bool, errors, no_keychain: bool = False
) -> subprocess.Popen:
    """Start the browser on the profile. It picks its own DevTools port and writes it
    into the profile, so a port always belongs to the profile it was read from."""
    profile.mkdir(parents=True, exist_ok=True)
    (profile / PORT_FILE).unlink(missing_ok=True)
    return subprocess.Popen(
        [
            browser,
            *(["--headless=new"] if headless else []),
            *keychain_flags(no_keychain),
            f"--user-data-dir={profile}",
            "--remote-debugging-port=0",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=errors,
    )


def devtools_port(chrome: subprocess.Popen, profile: Path, timeout: float) -> int | None:
    """The port this browser listens on, or None when it exited or never said."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and chrome.poll() is None:
        try:
            return int((profile / PORT_FILE).read_text().split()[0])
        except (OSError, ValueError, IndexError):
            time.sleep(0.2)
    return None


def wait_for_page(port: int, timeout: float) -> dict | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for target in targets(port) or []:
            if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                return target
        time.sleep(0.5)
    return None


def say_not_started(chrome: subprocess.Popen, errors) -> None:
    if chrome.poll() is None:
        print("[ERROR] the browser did not open a tab within 30s", file=sys.stderr)
        return
    errors.seek(0)
    said = errors.read().decode(errors="replace").strip().splitlines()
    print(
        f"[ERROR] the browser exited with code {chrome.returncode} before it was ready. "
        "The profile may be open in another browser."
        + ("".join(f"\n  {line[:300]}" for line in said[:5]) if said else ""),
        file=sys.stderr,
    )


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
        title = await page.evaluate("document.title")
        stamp("loaded", f"url={landed} title={title!r}")
        if landed.startswith("chrome-error:"):
            print(f"[ERROR] {url} could not be reached", file=sys.stderr)
            return 3
        if not same_page(url, landed):
            print(
                f"[ERROR] landed on {landed}, not {url}. The login has probably expired: "
                "run with --login and sign in again.",
                file=sys.stderr,
            )
            return 2
        if signed_out(title):
            print(
                f"[ERROR] {landed} shows the page for a visitor who is not signed in. "
                "The login has expired: run with --login and sign in again.",
                file=sys.stderr,
            )
            return 2
        await page.idle(dwell)
    return 0


class Parser(argparse.ArgumentParser):
    def error(self, message: str):
        self.print_usage(sys.stderr)
        self.exit(USAGE, f"{self.prog}: error: {message}\n")


def main() -> int:
    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("url", nargs="?", help="the Muse conversation page of the agent to wake")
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
        "--export-cookies",
        type=Path,
        metavar="FILE",
        help="write the profile's login cookies to FILE and exit; the file is a credential",
    )
    parser.add_argument(
        "--import-cookies",
        type=Path,
        metavar="FILE",
        help="put the cookies from FILE into the profile, then load the page as usual",
    )
    parser.add_argument(
        "--chrome",
        metavar="PATH",
        help="the Chrome or Chromium to run (default: the first one found)",
    )
    parser.add_argument(
        "--no-keychain",
        action="store_true",
        help="do not use the system's key store for the cookies; "
        "give it on every run of a profile, from the first",
    )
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
    if args.url is None and not args.export_cookies:
        parser.error("the conversation URL is required")
    if args.export_cookies and (args.url or args.login or args.import_cookies):
        parser.error("--export-cookies takes --profile and nothing else to do")
    if args.import_cookies and args.login:
        parser.error("--import-cookies replaces --login; use one")
    if args.export_cookies and not args.profile.is_dir():
        parser.error(f"{args.profile} is not a profile directory")
    cookies = read_cookies(args.import_cookies) if args.import_cookies else None
    if args.import_cookies and cookies is None:
        print(
            f"[ERROR] {args.import_cookies} is not a file that --export-cookies wrote.",
            file=sys.stderr,
        )
        return 1

    browser = find_browser(args.chrome)
    if browser is None:
        print(
            f"[ERROR] {args.chrome} is not a program that can be run."
            if args.chrome
            else "[ERROR] found no Chrome or Chromium. Install one, or name it with --chrome.",
            file=sys.stderr,
        )
        return 1

    # A wake run starts on a blank tab and navigates from there, so that the
    # trace sees the first request.
    first_page = args.url if args.login else "about:blank"
    headless = args.headless or bool(args.export_cookies)
    with tempfile.TemporaryFile() as errors:  # what the browser says, read if it fails to start
        return run(args, browser, first_page, headless, cookies, errors)


def run(args, browser: str, first_page: str, headless: bool, cookies, errors) -> int:
    chrome = launch(browser, args.profile, first_page, headless, errors, args.no_keychain)
    stamp("launched", f"profile={args.profile}{' headless' if headless else ''}")

    if args.login:
        print("Sign in, check that the conversation page shows, then quit this browser.")
        chrome.wait()
        stamp("exit", "login window closed")
        return 0

    port = devtools_port(chrome, args.profile, timeout=30)
    target = wait_for_page(port, timeout=30) if port else None
    if target is None:
        say_not_started(chrome, errors)
        if chrome.poll() is None:
            chrome.kill()
        return 1 if port is None else 3
    try:
        if args.export_cookies:
            count = export_cookies(port, args.export_cookies)
            if not count:
                print(f"[ERROR] {args.profile} holds no cookies: nothing written", file=sys.stderr)
                return 1
            stamp("exported", f"{count} cookies to {args.export_cookies}")
            return 0
        if cookies is not None:
            try:
                stamp("imported", f"{import_cookies(port, cookies)} cookies")
            except RuntimeError as exc:
                print(f"[ERROR] the browser refused the cookies ({exc})", file=sys.stderr)
                return 1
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
        quit_browser(chrome, port)
    stamp("exit", f"code={code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
