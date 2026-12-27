"""What is particular to this explorer: a total opens down to its records, and it says what is made up."""

from __future__ import annotations

from test_app import page, text  # noqa: F401

from explorer import figures as fx

TOTALS = fx.report("board")["headlines"]


def records(at):
    """The table under the picked total."""
    return next(d.value for d in at.dataframe if "Record" in d.value.columns)


def test_every_total_opens_down_to_its_records(page):  # noqa: F811
    for key, h in TOTALS.items():
        page.selectbox(key="total").set_value(key).run()
        assert not page.exception, key
        assert len(records(page)) == len(h["rows"]) and f"{len(h['rows'])} records." in text(page), key


def test_a_total_equals_its_records():
    assert all(h["value"] == h["added_up"] and h["state"] == "integrated" for h in TOTALS.values())


def test_the_two_figures_that_disagree_stand_together(page):  # noqa: F811
    said = text(page).replace("\\", "")
    assert all(x in said for x in ("$91,736,700", "$22,316,279", "-$10,996,875", "$114,000,000"))


def test_it_says_what_is_made_up_and_simulated(page):  # noqa: F811
    said = page.info[0].value
    assert "are made up" in said and "simulated" in said and "employment history" in said
    assert "A self-review by the author's own code." in text(page)
