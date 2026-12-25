"""One real headless load, on whatever Chrome or Chromium this machine has."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from muse_waker import find_browser

SCRIPT = Path(__file__).with_name("muse_waker.py")

# CI sets REQUIRE_BROWSER, so a runner without a browser fails there and is not skipped.
pytestmark = pytest.mark.skipif(
    find_browser() is None and not os.environ.get("REQUIRE_BROWSER"),
    reason="no Chrome or Chromium installed",
)


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/sign-in":
            self.send_response(302)
            self.send_header("Set-Cookie", "sid=s3cret; Max-Age=86400; HttpOnly; Path=/")
            self.send_header("Set-Cookie", "tab=1; Path=/")
            self.send_header("Location", "/private/home")
            self.end_headers()
        elif self.path.startswith("/private/"):
            signed_in = "sid=s3cret" in self.headers.get("Cookie", "")
            self.send_response(200 if signed_in else 302)
            self.send_header("Location", "/chat/login")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.startswith("/chat/"):
            body = b"<title>chat</title>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/front":
            body = "<title>Muse \u2014 Your Personal AI Agent from Meta</title>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/expired":
            self.send_response(302)
            self.send_header("Location", "/chat/login")
            self.end_headers()
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def wake(url: str | None, profile: Path, *more: str) -> subprocess.CompletedProcess:
    last = [url] if url else []
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--headless", "--dwell", "1", "--profile", str(profile)]
        + [*more, *last],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_the_page_loads_and_the_run_exits_zero(site, tmp_path):
    done = wake(f"{site}/chat/abc", tmp_path / "profile")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "loaded url=" in done.stdout and "title='chat'" in done.stdout


def test_a_redirect_to_another_page_exits_two(site, tmp_path):
    done = wake(f"{site}/expired", tmp_path / "profile")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "[ERROR] landed on" in done.stderr


def test_a_page_that_stays_put_but_shows_the_signed_out_title_exits_two(site, tmp_path):
    done = wake(f"{site}/front", tmp_path / "profile")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "not signed in" in done.stderr


def test_two_profiles_run_at_the_same_time(site, tmp_path):
    runs = [
        subprocess.Popen(
            [
                sys.executable,
                str(SCRIPT),
                "--headless",
                "--dwell",
                "3",
                "--profile",
                str(tmp_path / name),
                f"{site}/chat/{name}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        for name in ("first", "second")
    ]
    for run in runs:
        out, _ = run.communicate(timeout=120)
        assert run.returncode == 0, out


def test_a_login_moves_to_another_profile_as_a_cookie_file_and_stays_there(site, tmp_path):
    here, there, file = tmp_path / "here", tmp_path / "there", tmp_path / "cookies.json"
    assert wake(f"{site}/private/x", there).returncode == 2  # not signed in: sent to the login page
    assert wake(f"{site}/sign-in", here).returncode == 2  # signs in, and lands on another page

    file.write_text("old")
    file.chmod(0o644)
    done = wake(None, here, "--export-cookies", str(file))
    assert done.returncode == 0, done.stdout + done.stderr
    assert file.stat().st_mode & 0o777 == 0o600
    assert "s3cret" not in done.stdout + done.stderr
    # the cookie that ends with its browser session did not outlive the browser: only the other one
    assert [c["name"] for c in json.loads(file.read_text())] == ["sid"]

    done = wake(f"{site}/private/x", there, "--import-cookies", str(file))
    assert done.returncode == 0, done.stdout + done.stderr
    file.unlink()
    assert wake(f"{site}/private/x", there).returncode == 0  # the profile kept it


def test_a_login_imported_without_the_key_store_stays_in_the_profile(site, tmp_path):
    here, there, file = tmp_path / "here", tmp_path / "there", tmp_path / "cookies.json"
    assert wake(f"{site}/sign-in", here).returncode == 2
    assert wake(None, here, "--export-cookies", str(file)).returncode == 0

    done = wake(f"{site}/private/x", there, "--no-keychain", "--import-cookies", str(file))
    assert done.returncode == 0, done.stdout + done.stderr
    assert wake(f"{site}/private/x", there, "--no-keychain").returncode == 0


def test_a_command_line_that_cannot_run_is_not_mistaken_for_an_expired_login(tmp_path):
    profile, file = tmp_path / "p", tmp_path / "cookies.json"
    assert wake(None, profile).returncode == 64  # a wake needs a page
    assert wake("http://127.0.0.1:9/", profile, "--export-cookies", str(file)).returncode == 64
    done = wake(None, tmp_path / "mistyped", "--export-cookies", str(file))
    assert done.returncode == 64 and not file.exists() and not (tmp_path / "mistyped").exists()


def test_an_empty_profile_exports_nothing_and_a_bad_file_imports_nothing(site, tmp_path):
    profile, file = tmp_path / "p", tmp_path / "cookies.json"
    assert wake(f"{site}/chat/abc", profile).returncode == 0
    done = wake(None, profile, "--export-cookies", str(file))
    assert done.returncode == 1 and "holds no cookies" in done.stderr and not file.exists()
    file.write_text("not json")
    done = wake(f"{site}/chat/abc", profile, "--import-cookies", str(file))
    assert done.returncode == 1 and "[ERROR]" in done.stderr and "Traceback" not in done.stderr


def test_a_browser_that_does_not_start_is_said_at_once(tmp_path):
    done = wake("http://127.0.0.1:9/", tmp_path / "p", "--chrome", "true")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "exited with code 0 before it was ready" in done.stderr


def test_a_page_that_cannot_be_reached_is_not_an_expired_login(tmp_path):
    done = wake("http://127.0.0.1:9/", tmp_path / "p")
    assert done.returncode == 3, done.stdout + done.stderr
    assert "could not be reached" in done.stderr
