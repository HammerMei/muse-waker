"""Run with: uv run --with pytest --with websockets pytest poc/muse-waker"""

import pytest
from muse_waker import same_page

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
