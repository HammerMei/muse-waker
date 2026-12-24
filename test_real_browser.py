"""One real headless load, on whatever Chrome or Chromium this machine has."""

import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from muse_waker import find_browser

SCRIPT = Path(__file__).with_name("muse_waker.py")

pytestmark = pytest.mark.skipif(find_browser() is None, reason="no Chrome or Chromium installed")


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/chat/"):
            body = b"<title>chat</title>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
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


def wake(url: str, profile: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--headless", "--dwell", "1", "--profile", str(profile), url],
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
        for name in ("mallet", "billow")
    ]
    for run in runs:
        out, _ = run.communicate(timeout=120)
        assert run.returncode == 0, out
