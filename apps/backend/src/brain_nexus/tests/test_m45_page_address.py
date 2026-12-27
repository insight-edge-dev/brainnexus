"""Which page an address names (Mission 45, G46-10): one rule for approvals, looks, checks of links and references."""

from __future__ import annotations

import pytest

from brain_nexus.core import page_address as P
from brain_nexus.core import property_gate
from brain_nexus.core.guardian import page_content, search_page
from brain_nexus.memory import library
from brain_nexus.publishing import destinations

V, OTHER = "dQw4w9WgXcQ", "aaaaaaaaaaa"
WATCH = f"https://www.youtube.com/watch?v={V}"


@pytest.mark.parametrize(("a", "b"), [
    (WATCH, f"https://youtu.be/{V}"), (WATCH, f"https://youtu.be/{V}?si=Ab_1"), (WATCH, f"https://www.youtube.com/shorts/{V}"), (WATCH, f"https://m.youtube.com/watch?v={V}"),
    (WATCH, f"HTTPS://YOUTUBE.com:443/watch/?feature=shared&v={V}&utm_source=x"), (WATCH, f"youtube.com/live/{V}"),
    (f"{WATCH}&list=PL1", f"https://youtu.be/{V}?list=PL1"), (f"{WATCH}&list=PL1", f"https://www.youtube.com/watch?list=PL1&v={V}"),
    ("https://shop.example/a?b=2&a=1", "https://SHOP.example./a/?a=1&utm_campaign=x&b=2&gclid=1"), ("https://shop.example/a#prices", "https://shop.example/a"),
    ("https://shop.example/a?q=two%20words", "https://shop.example/a?q=two+words"),
])
def test_another_spelling_is_the_same_page(a, b):
    assert P.norm(a) == P.norm(b) and P.norm(P.norm(b)) == P.norm(b)


@pytest.mark.parametrize(("a", "b"), [
    (WATCH, f"https://www.youtube.com/watch?v={OTHER}"), (WATCH, "https://www.youtube.com/watch"), (WATCH, f"{WATCH}&list=PL1"), (WATCH, f"{WATCH}&t=90"),
    (WATCH, f"https://www.youtube.com/watch?v={V.lower()}"), (WATCH, f"https://www.youtube.com/watch?V={V}"), (WATCH, f"https://youtu.be/{V}?v={OTHER}"),
    (WATCH, f"https://www.youtube.com/watch?v={V}&v={OTHER}"), (WATCH, f"https://www.youtube.com/embed/{V}"), (WATCH, f"https://youtube.com.evil.example/watch?v={V}"),
    (WATCH, f"https://www.youtube.com@evil.example/watch?v={V}"), (WATCH, f"https://www.youtube.com:8443/watch?v={V}"), (WATCH, f"http://www.youtube.com/watch?v={V}"),
    ("https://shop.example/a", "https://shop.example/a?anything=1"), ("https://shop.example/a?id=1", "https://shop.example/a?id=2"), ("https://shop.example/a?id", "https://shop.example/a"),
    ("https://shop.example/a?x=1&x=2", "https://shop.example/a?x=2&x=1"), ("https://shop.example/a?x=%ff", "https://shop.example/a?x=%fe"),
    ("https://shop.example/a", "https://shop.example/a/b"), ("https://shop.example/a", "https://shop.example/A"), ("https://shop.example/a", "https://www.shop.example/a"),
    ("https://shop.example/#/item/1", "https://shop.example/#/item/2"), ("https://shop.example/a?si=1", "https://shop.example/a"),  # "si" says nothing outside YouTube
])
def test_what_may_be_another_page_is_another_page(a, b):
    assert P.norm(a) != P.norm(b)


def test_an_address_nobody_can_send_people_to_is_no_page():
    for bad in ("http://shop.example/a", "https://user@shop.example/", "https://shop.example:8443/", "javascript:alert(1)", "https://[bad", "", "https://shop.example/a/../b",
                "https://shop.example/a/%2e%2e/b", "https://shop.example/a/%2E./b"):
        assert P.public(bad) is None, bad
    assert P.public(" https://shop.example/file.v2/ ") == "https://shop.example/file.v2"


def test_an_approval_says_what_it_holds_for():
    assert P.covers(f"https://youtu.be/{V}").startswith("This video only.")
    assert "names no video" in P.covers("https://youtube.com/watch") and "names no video" in P.covers("https://www.youtube.com/watch?v=")
    assert "names no playlist" in P.covers("https://www.youtube.com/playlist") and P.covers("https://www.youtube.com/playlist?list=PL1").startswith("This page only.")
    assert P.covers("https://shop.example/a").startswith("This page only.")


def test_there_is_one_rule():
    assert destinations.norm is P.norm and page_content._bare is P.bare and search_page._bare is P.bare
    assert property_gate.page_address is P and library.same_address(f"http://youtu.be/{V}") == library.same_address(WATCH)
