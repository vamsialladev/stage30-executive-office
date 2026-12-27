"""The Results Explorer page itself. Needs Streamlit, so it is skipped where only the app's own tools are installed."""

from __future__ import annotations

from pathlib import Path

import pytest

testing = pytest.importorskip("streamlit.testing.v1")
from explorer import figures as fx  # noqa: E402

APP = str(Path(__file__).resolve().parents[2] / "explorer" / "streamlit_app.py")


@pytest.fixture
def page():
    at = testing.AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception
    return at


def text(at) -> str:
    return " ".join(
        str(x.value) for kind in ("markdown", "info", "warning", "caption", "title") for x in getattr(at, kind)
    )


def test_it_opens_on_the_answer_and_says_what_it_is(page):
    assert "Fund 30 proposals, and know the price." in page.warning[0].value.replace("\\", "")
    assert "synthetic data. This page calls no AI model." in page.info[0].value
    first = next(iter(fx.GROUPS))
    assert [m.value.replace("\\", "") for m in page.metric] == [f.expect for f in fx.load() if f.group == first]
    assert [t.label for t in page.tabs][: len(fx.GROUPS)] == list(fx.GROUPS.values())
    assert page.tabs[-1].label == "Evidence"
    asked = [e.label for e in page.tabs[0].expander]
    assert len(asked) == len(set(asked)) == 4  # a replaced version of a recommendation is not shown again


def test_every_headline_figure_is_on_the_page_with_its_source(page):
    shown = text(page).replace("\\", "")
    for f in fx.load():
        assert f.expect in shown and f"[{f.file}]" in shown, f.id


def test_the_figures_can_be_searched(page):
    one = fx.load()[0]
    page.text_input(key="search").set_value(one.id).run()
    assert not page.exception and f"of {len(fx.load())} figures." in text(page)
    page.text_input(key="search").set_value("no such figure").run()
    assert not page.exception and "Showing 0 of" in text(page)


def test_dollar_signs_never_turn_into_formulas(page):
    for x in (*page.markdown, *page.warning, *page.info):
        assert "$" not in x.value.replace("\\$", ""), x.value[:80]
