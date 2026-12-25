"""Run with: uv run --with pytest --with websockets pytest"""

import pytest

from muse_waker import keychain_flags, same_page, signed_out

PAGE = "https://example.test/chat/abc123"


@pytest.mark.parametrize(
    "landed",
    [
        PAGE,
        PAGE + "/",
        PAGE + "?tab=1#bottom",
        "https://EXAMPLE.test/chat/abc123",
    ],
)
def test_the_asked_for_page_is_recognised(landed):
    assert same_page(PAGE, landed)


@pytest.mark.parametrize(
    "landed",
    [
        "https://example.test/login?next=/chat/abc123",
        "https://accounts.example.test/chat/abc123",
        "https://example.test/chat/other",
        "https://example.test/",
    ],
)
def test_a_redirect_elsewhere_is_not_the_page(landed):
    assert not same_page(PAGE, landed)


def test_a_traced_request_is_printed_without_its_query(capsys):
    from muse_waker import print_request

    print_request(
        {
            "method": "Network.requestWillBeSent",
            "params": {
                "request": {"method": "POST", "url": "https://example.test/api/x?token=s3cret"}
            },
        }
    )
    print_request(
        {"method": "Network.webSocketCreated", "params": {"url": "wss://example.test/ws?k=v"}}
    )
    print_request({"method": "Network.loadingFinished", "params": {}})

    lines = capsys.readouterr().out.splitlines()
    assert [line.split(" ", 1)[1] for line in lines] == [
        "request POST https://example.test/api/x",
        "request WEBSOCKET wss://example.test/ws",
    ]


def test_the_browser_named_is_the_one_run_and_a_missing_one_is_none(tmp_path):
    import sys

    from muse_waker import find_browser

    assert find_browser(sys.executable) == sys.executable
    assert find_browser(str(tmp_path / "no-such-browser")) is None


def test_a_browser_on_the_path_is_found_when_no_app_is_installed(tmp_path, monkeypatch):
    import muse_waker

    program = tmp_path / "chromium"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    monkeypatch.setattr(muse_waker, "MAC_BROWSERS", ())
    monkeypatch.setenv("PATH", str(tmp_path))
    assert muse_waker.find_browser() == str(program)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert muse_waker.find_browser() is None


def test_a_file_that_is_not_a_cookie_export_is_none(tmp_path):
    from muse_waker import read_cookies

    file = tmp_path / "cookies.json"
    assert read_cookies(file) is None
    for text in ("not json", '{"name": "sid"}', '["sid"]'):
        file.write_text(text)
        assert read_cookies(file) is None
    file.write_text('[{"name": "sid", "value": "x"}]')
    assert read_cookies(file) == [{"name": "sid", "value": "x"}]


def test_the_title_of_the_signed_out_front_page_is_recognised_and_others_are_not():
    assert signed_out("Muse \u2014 Your Personal AI Agent from Meta")
    assert signed_out(" Muse \u2014 Your Personal AI Agent from Meta\n")
    assert not signed_out("Muse")
    assert not signed_out("")


def test_the_key_store_is_left_alone_only_when_asked_and_by_each_systems_own_flag():
    assert keychain_flags(False, "darwin") == []
    assert keychain_flags(True, "darwin") == ["--use-mock-keychain"]
    assert keychain_flags(True, "linux") == ["--password-store=basic"]
