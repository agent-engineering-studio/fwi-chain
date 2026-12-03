"""Overwintering the DC (#15), counting the skipped days (#16), limen-common (#17)."""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from typing import Any

import limen_common.danger
import pytest
from limen_common.reliability import Level

from fwi_chain import (
    DC_FLOOR,
    STANDARD_PARAMS,
    ChainPoint,
    ChainWalk,
    NoonObservation,
    catch_up,
    effis_class,
    overwintered_drought_code,
    overwintered_params,
    quantiles,
    walk_chain,
)
from fwi_chain.facts import walk_facts, walk_readings, walk_readings_facts

DRY = NoonObservation(
    temperature_c=30.0, relative_humidity_pct=25.0, wind_speed_kmh=20.0, rain_24h_mm=0.0
)
FIRST = date(2026, 7, 1)


def span(n: int, first: date = FIRST) -> list[date]:
    return [first + timedelta(days=i) for i in range(n)]


# ---------------------------------------------------------------------------
# Overwintering (Lawson & Armitage 2008)
# ---------------------------------------------------------------------------

# The published examples of cffdrs's overwinter_drought_code, with the values
# its own tests expect (tests/testthat/data/OverwinterDroughtCode_test_wDC_*.csv,
# two decimals).
CFFDRS_EXAMPLES = [
    # fall DC, winter rain (mm), a, b, expected
    (300.0, 110.0, 0.75, 0.75, 109.47),
    (300.0, 110.0, 1.0, 0.9, 16.35),
    (400.0, 99.0, 0.75, 0.75, 177.52),
    (250.0, 200.0, 0.75, 0.75, 15.0),
]


@pytest.mark.parametrize(("fall", "rain", "a", "b", "expected"), CFFDRS_EXAMPLES)
def test_overwintering_matches_the_published_examples(
    fall: float, rain: float, a: float, b: float, expected: float
) -> None:
    dc = overwintered_drought_code(fall, rain, carry_over=a, wetting=b)
    assert dc == pytest.approx(expected, abs=0.005)


def test_a_wet_winter_starts_from_the_floor() -> None:
    assert overwintered_drought_code(600.0, 500.0, carry_over=0.75, wetting=0.75) == DC_FLOOR


def test_a_dry_winter_carries_a_dry_fall() -> None:
    """With everything carried and no precipitation, the fall DC comes back unchanged."""
    dc = overwintered_drought_code(500.0, 0.0, carry_over=1.0, wetting=0.75)
    assert dc == pytest.approx(500.0)


def test_less_winter_rain_means_a_higher_start() -> None:
    dcs = [
        overwintered_drought_code(450.0, rain, carry_over=0.75, wetting=0.75)
        for rain in (200.0, 100.0, 50.0, 10.0)
    ]
    assert dcs == sorted(dcs)


@pytest.mark.parametrize(
    ("fall", "rain", "a", "b"),
    [
        (-1.0, 100.0, 0.75, 0.75),
        (math.nan, 100.0, 0.75, 0.75),
        (300.0, -5.0, 0.75, 0.75),
        (300.0, math.inf, 0.75, 0.75),
        (300.0, 100.0, 1.2, 0.75),
        (300.0, 100.0, 0.75, -0.1),
        (300.0, 100.0, math.nan, 0.75),
        (300.0, 0.0, 0.0, 0.75),  # nothing carried, nothing wetted
    ],
)
def test_overwintering_refuses_impossible_inputs(
    fall: float, rain: float, a: float, b: float
) -> None:
    with pytest.raises(ValueError):
        overwintered_drought_code(fall, rain, carry_over=a, wetting=b)


def test_overwintered_params_change_only_the_dc_start() -> None:
    params = overwintered_params(
        STANDARD_PARAMS, fall_dc=300.0, winter_rain_mm=110.0, carry_over=0.75, wetting=0.75
    )
    assert params.dc_start == pytest.approx(109.47, abs=0.005)
    assert params.ffmc_start == STANDARD_PARAMS.ffmc_start
    assert params.dmc_start == STANDARD_PARAMS.dmc_start
    assert params.day_length_dc == STANDARD_PARAMS.day_length_dc
    assert params.constants == STANDARD_PARAMS.constants


def test_a_season_started_after_a_dry_winter_has_a_higher_dc() -> None:
    days = span(10)
    observations = dict.fromkeys(days, DRY)
    params = overwintered_params(
        STANDARD_PARAMS, fall_dc=400.0, winter_rain_mm=99.0, carry_over=0.75, wetting=0.75
    )
    cold = walk_chain(observations, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
    warm = walk_chain(observations, days, start=None, params=params, max_gap_days=7)
    assert warm[0].chain_days == cold[0].chain_days == 1
    assert all(
        w.outputs.state.dc > c.outputs.state.dc + 150 for w, c in zip(warm, cold, strict=True)
    )


# ---------------------------------------------------------------------------
# The skipped days
# ---------------------------------------------------------------------------


def test_a_full_window_skips_nothing() -> None:
    days = span(5)
    walked = walk_chain(
        dict.fromkeys(days, DRY), days, start=None, params=STANDARD_PARAMS, max_gap_days=7
    )
    assert isinstance(walked, ChainWalk)
    assert walked.skipped == ()
    assert walked.window_days == 5
    assert walked.skipped_share == 0.0
    assert not walked.is_thin(0.0)
    reliability = walked.reliability(0.2)
    assert reliability.score == 1.0
    assert reliability.level is Level.GOOD


def test_the_skipped_days_are_counted_and_named() -> None:
    days = span(10)
    holes = {days[2], days[5], days[6]}
    observations = {d: DRY for d in days if d not in holes}
    walked = walk_chain(observations, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
    assert len(walked) == 7
    assert walked.skipped == tuple(sorted(holes))
    assert walked.skipped_share == pytest.approx(0.3)
    assert walked.is_thin(0.2)
    assert not walked.is_thin(0.3)  # at the limit is not above it


def test_a_thin_chain_loses_reliability() -> None:
    days = span(10)
    observations = dict.fromkeys(days[::2], DRY)  # half the days
    walked = walk_chain(observations, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
    within = walked.reliability(0.5)
    thin = walked.reliability(0.2)
    assert within.score == pytest.approx(0.5)
    assert thin.score == pytest.approx(0.25)
    assert thin.level is Level.POOR
    assert any("thin" in r for r in thin.reasons)
    assert "5 of 10 days skipped" in within.reasons[0]


def test_nothing_to_walk_is_not_measured() -> None:
    empty = walk_chain({}, [], start=None, params=STANDARD_PARAMS, max_gap_days=7)
    assert empty == []
    assert empty.skipped_share is None
    assert not empty.is_thin(0.0)
    assert not empty.reliability(0.2).measured
    days = span(3)
    none = walk_chain({}, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
    assert none.skipped == tuple(days)
    assert not none.reliability(0.2).measured


@pytest.mark.parametrize("share", [-0.1, 1.5])
def test_the_share_is_a_share(share: float) -> None:
    walked = walk_chain({}, span(2), start=None, params=STANDARD_PARAMS, max_gap_days=7)
    with pytest.raises(ValueError):
        walked.is_thin(share)
    with pytest.raises(ValueError):
        walked.reliability(share)


def test_a_walk_is_still_a_list() -> None:
    """Old callers compare, slice and index the answer as a list: nothing changes for them."""
    days = span(3)
    walked = walk_chain(
        dict.fromkeys(days, DRY), days, start=None, params=STANDARD_PARAMS, max_gap_days=7
    )
    assert walked == list(walked)
    assert walked[-1].day == days[-1]
    assert "skipped=()" in repr(walked)


def test_catch_up_counts_the_days_it_skipped() -> None:
    start = ChainPoint(day=FIRST, state=STANDARD_PARAMS.initial_state, chain_days=10)
    days = span(4, FIRST + timedelta(days=1))
    observations = {days[0]: DRY, days[3]: DRY}
    walked = catch_up(observations, days[-1], start=start, params=STANDARD_PARAMS, max_gap_days=7)
    assert walked.skipped == (days[1], days[2])
    assert walked.window_days == 4


def test_the_facts_name_the_skipped_days() -> None:
    readings: list[list[Any]] = [
        ["2026-07-01", 30, 25, 20, 0],
        ["2026-07-02", None, 25, 20, 0],  # not measured
        # 2026-07-03: no row at all
        ["2026-07-04", 30, 25, 20, 0],
    ]
    walked, _ = walk_readings(readings)
    assert walked.skipped == (date(2026, 7, 2), date(2026, 7, 3))
    facts = walk_readings_facts(readings)
    assert facts["walked_days"] == 2
    assert facts["skipped_days"] == ["2026-07-02", "2026-07-03"]
    assert facts["skipped_share"] == 0.5
    assert walk_readings([])[0] == []


def test_facts_of_a_plain_list_say_nothing_about_skipped_days() -> None:
    days = span(2)
    walked = list(
        walk_chain(
            dict.fromkeys(days, DRY), days, start=None, params=STANDARD_PARAMS, max_gap_days=7
        )
    )
    facts = walk_facts(walked, params=STANDARD_PARAMS)
    assert "skipped_days" not in facts


# ---------------------------------------------------------------------------
# limen-common
# ---------------------------------------------------------------------------


def test_the_danger_class_is_limen_commons() -> None:
    assert effis_class is limen_common.danger.effis_class
    assert effis_class(11.2) == "moderate"
    assert effis_class(None) is None


def _old_quantiles(values: list[float]) -> list[float]:
    """The method of fwi-chain 2.0, to show the move changed no number."""
    ordered = sorted(values)
    n = len(ordered)
    out = []
    for level in (5.0 * i for i in range(21)):
        pos = level / 100.0 * (n - 1)
        low = int(pos)
        high = min(low + 1, n - 1)
        out.append(ordered[low] + (ordered[high] - ordered[low]) * (pos - low))
    return out


def test_the_quantiles_are_the_same_numbers_as_before() -> None:
    rng = random.Random(15)
    for n in (*range(1, 60), 365, 1000, 4321):
        values = [round(rng.uniform(0, 80), 1) for _ in range(n)]
        assert quantiles(values) == _old_quantiles(values)


def test_a_nan_is_not_a_value() -> None:
    assert quantiles([1.0, math.nan, 3.0]) == quantiles([1.0, 3.0])
    with pytest.raises(ValueError):
        quantiles([math.nan])
