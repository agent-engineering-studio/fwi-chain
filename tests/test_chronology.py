"""The chronology of a walk (#19): strictly increasing days, time apart from observations."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from fwi_chain import (
    STANDARD_PARAMS,
    ChainPoint,
    ChainWalk,
    NoonObservation,
    catch_up,
    correct_rain,
    rewalk_with_rain,
    walk_chain,
)

DRY = NoonObservation(
    temperature_c=30.0, relative_humidity_pct=25.0, wind_speed_kmh=20.0, rain_24h_mm=0.0
)
FIRST = date(2026, 7, 1)


def span(n: int, first: date = FIRST) -> list[date]:
    return [first + timedelta(days=i) for i in range(n)]


def walk(
    days: list[date], *, start: ChainPoint | None = None, require_contiguous: bool = False
) -> ChainWalk:
    return walk_chain(
        dict.fromkeys(days, DRY),
        days,
        start=start,
        params=STANDARD_PARAMS,
        max_gap_days=7,
        require_contiguous=require_contiguous,
    )


def point(day: date) -> ChainPoint:
    return ChainPoint(day=day, state=STANDARD_PARAMS.initial_state, chain_days=3)


# ---------------------------------------------------------------------------
# Invalid chronology is refused
# ---------------------------------------------------------------------------


def test_a_repeated_day_is_refused() -> None:
    """Repeating a day would advance its state twice on the same weather."""
    days = span(3)
    with pytest.raises(ValueError, match="repeated"):
        walk([days[0], days[1], days[1], days[2]])


def test_descending_days_are_refused() -> None:
    with pytest.raises(ValueError, match="out of order"):
        walk(list(reversed(span(3))))


@pytest.mark.parametrize("offset", [0, 1, 5])
def test_a_start_at_or_after_the_first_day_is_refused(offset: int) -> None:
    with pytest.raises(ValueError, match="strictly before"):
        walk(span(3), start=point(FIRST + timedelta(days=offset)))


def test_an_empty_window_with_any_start_is_still_empty() -> None:
    walked = walk([], start=point(FIRST))
    assert list(walked) == []
    assert walked.elapsed_days == 0


def test_rewalk_refuses_rows_out_of_order_or_not_after_the_start() -> None:
    rows = list(walk(span(4)))
    with pytest.raises(ValueError, match="repeated"):
        rewalk_with_rain(
            [rows[1], rows[1]], rows[0].point, {}, params=STANDARD_PARAMS, max_gap_days=7
        )
    with pytest.raises(ValueError, match="out of order"):
        rewalk_with_rain(
            [rows[2], rows[1]], rows[0].point, {}, params=STANDARD_PARAMS, max_gap_days=7
        )
    with pytest.raises(ValueError, match="strictly before"):
        rewalk_with_rain(rows, rows[0].point, {}, params=STANDARD_PARAMS, max_gap_days=7)


def test_correct_rain_refuses_a_series_out_of_order() -> None:
    rows = list(walk(span(4)))
    with pytest.raises(ValueError, match="out of order"):
        correct_rain(
            [rows[0], rows[2], rows[1]],
            since=rows[1].day,
            rain={},
            params=STANDARD_PARAMS,
            max_gap_days=7,
        )


# ---------------------------------------------------------------------------
# Observations and elapsed time are kept apart
# ---------------------------------------------------------------------------


def test_a_contiguous_window_has_nothing_omitted() -> None:
    walked = walk(span(5))
    assert walked.advanced_days == 5
    assert walked.window_days == 5
    assert walked.elapsed_days == 5
    assert walked.omitted == ()
    assert walked.longest_gap_days == 0


def test_a_gap_in_the_listed_days_is_counted_not_walked() -> None:
    """window_days counts the listed days; elapsed_days and omitted show the gap."""
    days = [FIRST, FIRST + timedelta(days=1), FIRST + timedelta(days=4)]
    walked = walk(days)
    assert walked.advanced_days == 3
    assert walked.window_days == 3
    assert walked.skipped_share == 0.0  # as in 2.1.0: only listed days count there
    assert walked.elapsed_days == 5
    assert walked.omitted == (FIRST + timedelta(days=2), FIRST + timedelta(days=3))
    assert walked.longest_gap_days == 2


def test_require_contiguous_refuses_a_gap() -> None:
    days = [FIRST, FIRST + timedelta(days=2)]
    with pytest.raises(ValueError, match="contiguous"):
        walk(days, require_contiguous=True)
    assert walk(span(3), require_contiguous=True).advanced_days == 3


def test_skipped_and_omitted_days_make_one_gap() -> None:
    """A skipped day and the omitted days next to it are one stretch without advance."""
    days = [FIRST, FIRST + timedelta(days=1), FIRST + timedelta(days=4), FIRST + timedelta(days=5)]
    observations = {d: DRY for d in days if d != FIRST + timedelta(days=1)}
    walked = walk_chain(observations, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
    assert walked.skipped == (FIRST + timedelta(days=1),)
    assert walked.advanced_days == 3
    assert walked.longest_gap_days == 3  # days 2, 3 and 4 of the window


def test_trailing_skipped_days_count_in_the_longest_gap() -> None:
    days = span(5)
    observations = {days[0]: DRY}
    walked = walk_chain(observations, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
    assert walked.longest_gap_days == 4


def test_a_leap_day_is_a_calendar_day() -> None:
    days = [date(2028, 2, 28), date(2028, 3, 1)]
    walked = walk(days)
    assert walked.omitted == (date(2028, 2, 29),)
    assert walked.elapsed_days == 3
    leap = span(3, date(2028, 2, 28))
    assert leap[1] == date(2028, 2, 29)
    assert walk(leap, require_contiguous=True).elapsed_days == 3


def test_a_long_internal_gap_does_not_restart_the_chain() -> None:
    """Documented policy: only the distance from ``start`` restarts; the gap is reported."""
    days = [FIRST, FIRST + timedelta(days=30)]
    walked = walk(days, start=point(FIRST - timedelta(days=1)))
    assert [d.chain_days for d in walked] == [4, 5]
    assert walked.longest_gap_days == 29


def test_a_start_beyond_max_gap_still_restarts() -> None:
    walked = walk(span(2), start=point(FIRST - timedelta(days=8)))
    assert [d.chain_days for d in walked] == [1, 2]
    walked = walk(span(2), start=point(FIRST - timedelta(days=7)))
    assert [d.chain_days for d in walked] == [4, 5]


def test_catch_up_is_unchanged_for_a_valid_chain() -> None:
    first = walk(span(3))
    target = FIRST + timedelta(days=5)
    observations = dict.fromkeys(span(6), DRY)
    caught = catch_up(
        observations, target, start=first[-1].point, params=STANDARD_PARAMS, max_gap_days=7
    )
    whole = walk(span(6))
    assert [d.outputs for d in caught] == [d.outputs for d in whole[3:]]
    assert caught.elapsed_days == 3
    assert caught.omitted == ()


def test_catch_up_with_a_start_on_the_target_walks_nothing() -> None:
    caught = catch_up(
        {FIRST: DRY}, FIRST, start=point(FIRST), params=STANDARD_PARAMS, max_gap_days=7
    )
    assert list(caught) == []
