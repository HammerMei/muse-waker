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
