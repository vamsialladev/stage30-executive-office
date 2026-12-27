"""The Results Explorer's figures come from the saved reports, and nothing else. Synthetic data only."""

from __future__ import annotations

import dataclasses
import re

import pytest

from explorer import figures as fx

GOOD = fx.load()[0]


def test_every_figure_reads_what_is_published():
    assert fx.problems() == []


def test_the_exports_it_reads_are_the_ones_in_the_manifest():
    assert fx.changed_exports() == []


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"expect": "nothing like it"}, "expects 'nothing like it'"),
        ({"fields": ["nothing.here"]}, "cannot read"),
        ({"file": "reports/stage-30/nothing.json"}, "cannot read"),
        ({"group": "other"}, "unknown group"),
        ({"result": "GREAT"}, "unknown result"),
    ],
)
def test_a_wrong_figure_is_caught(change, says):
    assert any(says in p for p in fx.problems([dataclasses.replace(GOOD, **change)]))


def test_a_repeated_id_is_caught():
    assert any("duplicate id" in p for p in fx.problems([GOOD, GOOD]))


def test_values_are_written_the_way_people_read_them():
    assert [fx.render(-331447, "usd"), fx.render(581212, "cents")] == ["-$3,314", "$5,812.12"]
    assert [fx.render(350, "bp"), fx.render(1200, "plain"), fx.render(None, "plain")] == [
        "3.5%",
        "1,200",
        "not measured yet",
    ]


def test_search_filters_by_text_and_part():
    figures = fx.load()
    assert fx.search(figures, "", []) == figures
    assert GOOD in fx.search(figures, GOOD.label, []) and fx.search(figures, "no such figure", []) == []
    assert all(f.group == GOOD.group for f in fx.search(figures, "", [GOOD.group]))


def test_the_explorer_only_reads():
    """No network, no database, no writing, no key, and no import of the app that could change a record."""
    for page in (fx.ROOT / "explorer").glob("*.py"):
        code = page.read_text(encoding="utf-8")
        assert not re.search(
            r"write_|open\(|\brequests\b|urllib|sqlite|environ|secrets|subprocess|\bmeridian\b", code
        ), page.name
