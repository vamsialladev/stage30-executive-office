"""The board office in a real browser: the decision, a challenged saving, a crisis, 13 role views, and accessibility."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser
AXE = Path(os.environ.get("AXE_PATH", Path(__file__).parents[2] / "node_modules/axe-core/axe.min.js"))
CAIO, BOARD, CFO, OPS, DIRECTOR = "u-group-caio", "u-group-board", "u-group-cfo", "u-group-ops", "u-group-program"
PAGES = [("/board", CAIO), ("/board/headline/H-09", BOARD), ("/board/headline/H-08", BOARD), ("/board/headline/H-13", BOARD), ("/board/compare", CAIO), ("/board/divisions", CFO),
         ("/board/gaps", BOARD), ("/board/crisis", OPS), ("/board/crisis", CFO), ("/board/crisis", CAIO), ("/board/stages", BOARD), ("/board/versions", BOARD), ("/board/version/1", BOARD), ("/board/role/caio", BOARD)]


def press(page, form):
    at = page.locator(f"form[data-api$='{form}']")
    at.locator("[role=status]").evaluate("e => { e.textContent = '' }")  # or a second press reads the first answer
    at.locator("button[type=submit]").click()
    expect(at.locator("[role=status]")).not_to_be_empty()
    return at.locator("[role=status]").inner_text()


def tab_to(page, selector):
    for _ in range(150):
        page.keyboard.press("Tab")
        if page.evaluate("s => document.activeElement.matches(s)", selector):
            assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"
            return
    raise AssertionError(f"Tab never reached {selector}")


def test_a_reader_gets_to_the_records_with_the_keyboard(board_site, open_page):
    page = open_page("/board", BOARD)
    tab_to(page, "a[href='/board/headline/H-08']")
    page.keyboard.press("Enter")
    page.wait_for_url("**/board/headline/H-08")
    text = page.inner_text("main")
    assert "$91,736,700" in text and "Options that were not chosen" in text and "$114,000,000" in text


def test_a_challenged_saving_changes_the_total_and_the_version(board_day, open_page):
    """The path of the walkthrough, on a day when nobody has recommended anything."""
    page = open_page("/board", CAIO)
    page.fill("#reason", "Both shocks are in it")
    assert press(page, "/recommendations") == "Saved."
    page = open_page("/board/headline/H-09", BOARD)
    assert "$1,150,000" in page.inner_text("main")
    page.select_option("#entry", "FIN-300002")
    page.fill("#reason", "The invoice is from last year")
    assert press(page, "/challenges") == "Saved."
    page = open_page("/board/version/1", BOARD, expect_errors=True)
    page.fill("#yes", "Looks fine")
    assert "CFO" in press(page, "/approve")
    page = open_page("/board/headline/H-09", CFO)
    page.fill("#message", "It belongs to FY2026")
    assert press(page, "/challenges/CHL-300001") == "Saved."
    text = open_page("/board/headline/H-09", BOARD).inner_text("main")
    assert "$730,000" in text and "On record, and not counted" in text
    page = open_page("/board", CAIO)
    assert "It no longer counts" in page.inner_text("main")
    page.fill("#reason", "Without the withdrawn saving")
    assert press(page, "/recommendations") == "Saved."
    page = open_page("/board/version/2", BOARD)
    page.fill("#yes", "I opened the records")
    assert press(page, "/approve") == "Saved."
    text = open_page("/board/versions", BOARD).inner_text("main")
    assert "Approved" in text and "Replaced by a newer version" in text


def test_first_the_crisis_then_the_integration(board_day, open_page):
    page = open_page("/board/crisis", OPS)
    page.fill("#what", "The payment assistant gave a wrong reason")
    assert press(page, "/crisis") == "Saved."
    page = open_page("/board/crisis", DIRECTOR, expect_errors=True)
    page.fill("#start", "The team is ready")
    assert "the crisis to be closed" in press(page, "/integration/start")
    page = open_page("/board/crisis", OPS)
    page.fill("#next", "2027-01-07T17:00")
    page.fill("#known", "One customer got a wrong reason")
    page.fill("#unknown", "Whether there are more")
    assert press(page, "/crisis/messages") == "Saved."
    assert "Whether there are more" in open_page("/board/crisis", BOARD).inner_text("main")


def test_a_no_keeps_the_question_open(board_day, open_page):
    page = open_page("/board/crisis", CFO)
    page.select_option("#question", "price")
    page.fill("#answer", "Nobody has asked for a price")
    assert press(page, "/integration/answers") == "Saved."
    text = open_page("/board/crisis", CFO).inner_text("main")
    assert "Still open. No: Nobody has asked for a price" in text and "3 of 3 questions are open" in text


def test_both_shocks_can_be_looked_up(board_site, open_page):
    page = open_page("/board/compare", CAIO)
    page.locator("form[data-api$='/combined-shock'] button").click()
    page.wait_for_url("**/board/compare?scenario=*")
    page = open_page("/board/compare", CAIO, expect_errors=True)
    page.fill("#ceiling", "30000000")
    assert "has not worked out this case" in press(page, "/combined-shock")


def test_other_people_and_unknown_pages(board_site, open_page):
    assert "Outlook for the year" not in open_page("/board", "u-como-2", expect_errors=True).inner_text("main")
    for path in ("/board/headline/H-99", "/board/role/king", "/board/version/99"):
        assert "There is no" in open_page(path, CAIO, expect_errors=True).inner_text("main")


@pytest.mark.parametrize("width", [375, 1280])
def test_board_pages_at_two_widths_without_errors(board_site, open_page, width):
    for path, user in PAGES:
        page = open_page(path, user, width)
        assert page.evaluate("document.documentElement.scrollWidth") <= width, f"{path} scrolls sideways at {width}"
        assert page.locator("h1").count() == 1, path
        wide = page.evaluate("[...document.querySelectorAll('main table')].filter(t => t.scrollWidth > "
                             "t.parentElement.clientWidth + 1).length")
        assert wide == 0, f"{path}: a table is cut off at {width}"
        assert "None of these roles is part of anybody's employment history" in page.inner_text("body"), path


@pytest.mark.parametrize("dark", [False, True])
def test_board_pages_pass_axe(board_site, open_page, dark):
    if not AXE.exists():
        pytest.skip("axe-core is not installed; set AXE_PATH")
    for path, user in PAGES:
        page = open_page(path, user, dark=dark)
        page.evaluate(AXE.read_text(encoding="utf-8"))
        found = page.evaluate("axe.run().then(r => r.violations.map(v => v.id + ': ' + v.nodes[0].html))")
        assert found == [], f"{path}: {found}"
