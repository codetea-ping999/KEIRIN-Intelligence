"""直近4か月 columns on the race card and the form_z feature."""

import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from keirin_intelligence.model import LineAwareModel, race_features
from keirin_intelligence.racecard import load_cards

TEMPLATES = Path(__file__).resolve().parents[1] / "data" / "templates"
CARD = load_cards(TEMPLATES)["EXAMPLE-0001"]


def by_car(card, car):
    return next(e for e in card.entries if e.car_number == car)


def test_form_columns_load_and_blank_stays_none():
    one, five = by_car(CARD, 1), by_car(CARD, 5)
    assert (one.win_rate_4m, one.top2_rate_4m, one.top3_rate_4m) == (25.0, 50.0, 66.7)
    assert (one.kimarite_sashi, one.kimarite_mark) == (3, 1)
    assert five.top3_rate_4m is None and five.kimarite_nige is None


def test_form_z_ranks_riders_and_leaves_missing_at_zero():
    feats = race_features(CARD)
    assert feats[1]["form_z"] > feats[4]["form_z"] > feats[6]["form_z"]
    assert feats[5]["form_z"] == 0.0


def test_better_recent_form_raises_win_probability():
    worse = replace(CARD, entries=tuple(
        replace(e, top3_rate_4m=10.0, top2_rate_4m=5.0, win_rate_4m=0.0)
        if e.car_number == 1 else e for e in CARD.entries))
    model = LineAwareModel()
    assert model.predict(CARD).win[1] > model.predict(worse).win[1]


def test_card_without_form_columns_has_no_form_effect():
    bare = replace(CARD, entries=tuple(replace(e, top3_rate_4m=None) for e in CARD.entries))
    assert all(f["form_z"] == 0.0 for f in race_features(bare).values())


@pytest.mark.parametrize("cols", ["30.0,20.0,50.0", "10.0,20.0,130.0"])
def test_inconsistent_rates_rejected(tmp_path, cols):
    shutil.copytree(TEMPLATES, tmp_path, dirs_exist_ok=True)
    entries = tmp_path / "entries.csv"
    entries.write_text(entries.read_text(encoding="utf-8").replace("25.0,50.0,66.7", cols),
                       encoding="utf-8")
    with pytest.raises(ValueError, match="rate"):
        load_cards(tmp_path)
