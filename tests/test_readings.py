"""The facts from noon readings as rows, and the text check as data.

These are the functions a tool server, or an assistant, calls in one line:
the readings come as rows, the answers go back as plain data.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

import fwi_chain
from fwi_chain import CFFDRS_PARAMS, STANDARD_PARAMS, ChainPoint, FwiState, advance
from fwi_chain.check import check_answer
from fwi_chain.facts import (
    ANSWER_RULES,
    RULE,
    distribution_facts,
    explain_day_facts,
    observations_from_readings,
    resume_point,
    start_params,
    walk_readings,
    walk_readings_facts,
)

READINGS: list[list[Any]] = [
    ["2026-07-01", 30.0, 25.0, 20.0, 0.0],
    ["2026-07-02", 31.0, 22.0, 18.0, 0.0],
    ["2026-07-03", None, None, None, None],  # not measured: skipped
    ["2026-07-04", 24.0, 60.0, 8.0, 12.4],
]


def test_the_rules_for_whoever_words_the_answers() -> None:
    assert fwi_chain.ANSWER_RULES is ANSWER_RULES
    assert "not an alert" in ANSWER_RULES and "never filled with zeros" in ANSWER_RULES
    assert RULE in ANSWER_RULES and "check_answer" in ANSWER_RULES


def test_walk_is_the_chain_and_a_day_not_measured_is_skipped() -> None:
    w = walk_readings_facts(READINGS, spinup_days=30)
    first = advance(
        STANDARD_PARAMS.initial_state,
        month=7,
        temperature_c=30.0,
        relative_humidity_pct=25.0,
        wind_speed_kmh=20.0,
        rain_24h_mm=0.0,
        params=STANDARD_PARAMS,
    )
    assert w["series"][0]["fwi"] == round(first.fwi, 1)
    assert [row["day"] for row in w["series"]] == ["2026-07-01", "2026-07-02", "2026-07-04"]
    assert w["walked_days"] == 3 and w["rain_total_mm"] == 12.4
    assert w["last"]["settled"] is False and w["rule"] == RULE
    assert w["last"]["change"]["drivers"][0]["input"] == "rain"
    json.dumps(w)  # plain data


def test_walk_resumes_from_a_stored_point_and_from_other_start_codes() -> None:
    resume = {"day": "2026-06-30", "ffmc": 90.0, "dmc": 80.0, "dc": 500.0, "chain_days": 60}
    w = walk_readings_facts(READINGS[:1], resume=resume)
    assert w["last"]["chain_days"] == 61 and w["series"][0]["dc"] > 500.0
    seeded = walk_readings_facts(READINGS[:1], start_codes={"dc": 300.0})
    assert 300.0 < seeded["series"][0]["dc"] < 320.0


def test_walk_names_the_constants_and_can_take_cffdrs() -> None:
    report = walk_readings_facts(READINGS[:1])
    program = walk_readings_facts(READINGS[:1], constants="cffdrs")
    assert report["constants"] == "1987" and report["last"]["constants"] == "1987"
    assert program["constants"] == "cffdrs" and program["last"]["constants"] == "cffdrs"
    first = advance(
        CFFDRS_PARAMS.initial_state,
        month=7,
        temperature_c=30.0,
        relative_humidity_pct=25.0,
        wind_speed_kmh=20.0,
        rain_24h_mm=0.0,
        params=CFFDRS_PARAMS,
    )
    assert program["series"][0]["ffmc"] == round(first.state.ffmc, 1)
    seeded = walk_readings_facts(READINGS[:1], start_codes={"dc": 300.0}, constants="cffdrs")
    assert seeded["constants"] == "cffdrs"


def test_the_pieces_of_a_walk() -> None:
    observations = observations_from_readings(READINGS)
    assert sorted(observations) == [date(2026, 7, 1), date(2026, 7, 2), date(2026, 7, 4)]
    assert observations[date(2026, 7, 4)].rain_24h_mm == 12.4
    assert start_params() is STANDARD_PARAMS
    assert start_params(constants="cffdrs") is CFFDRS_PARAMS
    other = start_params({"ffmc": 88.0}, "cffdrs")
    assert other.ffmc_start == 88.0 and other.dmc_start == STANDARD_PARAMS.dmc_start
    assert other.constants == "cffdrs"
    assert resume_point(None) is None and resume_point({}) is None
    assert resume_point({"day": "2026-06-30", "ffmc": 90, "dmc": 80, "dc": 500}) == ChainPoint(
        day=date(2026, 6, 30), state=FwiState(ffmc=90.0, dmc=80.0, dc=500.0), chain_days=0
    )
    walked, params = walk_readings(READINGS)
    assert params is STANDARD_PARAMS and [d.day.day for d in walked] == [1, 2, 4]


def test_explain_percentile_and_check() -> None:
    values = [float(v) for v in range(101)]
    e = explain_day_facts(READINGS, "2026-07-04", month_values=values)
    assert e["change"]["previous_day"] == "2026-07-02"
    assert e["climatology"]["median_fwi"] == 50.0
    assert explain_day_facts(READINGS, date(2026, 7, 4)) == explain_day_facts(
        READINGS, "2026-07-04"
    )
    first = explain_day_facts(READINGS, "2026-07-01")
    assert "change" not in first and "climatology" not in first
    p = distribution_facts(values, value=92.5)
    assert p["percentile"] == 92.5 and p["effis_class"] == "very extreme"
    wrong_unit = f"it rained {e['observation']['rain_24h_mm']} %"
    c = check_answer(wrong_unit, e)
    assert c["faithful"] is False and c["misquotes"][0]["fault"] == "unit"
    assert check_answer("it rained 12.4 mm", e) == {"misquotes": [], "faithful": True}
    json.dumps(c)


@pytest.mark.parametrize(
    ("call", "error", "message"),
    [
        (lambda: explain_day_facts(READINGS, "2026-07-03"), ValueError, "has no readings"),
        (
            lambda: walk_readings_facts([["2026-07-01", None, None, None, None]]),
            ValueError,
            "no day was walked",
        ),
        (lambda: walk_readings_facts([["2026-07-01", 30.0]]), ValueError, "has 2 values"),
        (
            lambda: walk_readings_facts([["yesterday", 30.0, 25.0, 20.0, 0.0]]),
            ValueError,
            "yesterday",
        ),
        (
            lambda: walk_readings_facts(READINGS[:1], resume={"day": "2026-06-30"}),
            KeyError,
            "ffmc",
        ),
        (lambda: distribution_facts([]), ValueError, "needs values"),
    ],
)
def test_what_the_library_refuses_is_an_error_with_its_reason(
    call: Any, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message):
        call()
