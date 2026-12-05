"""Walking the chain over many days, and re-walking it when better rain arrives.

:func:`fwi_chain.advance` is one day. A service that keeps a chain alive has
to do three more things, and they are the same wherever the weather comes
from and wherever the state is stored:

* resume from the last stored day, across days with no observation, without
  welding the chain over a gap too long to mean anything
  (:func:`walk_chain`, :func:`days_to_walk`);
* compute a forecast day without ever storing it (:func:`writable_days`);
* redo the last days when a better rain measurement turns up, keeping the
  temperature, humidity and wind already used (:func:`rewalk_with_rain`,
  :func:`correct_rain`).

Everything here is a pure function of its arguments. Days are
:class:`datetime.date` values the caller supplies: nothing reads a clock, so
"today" is always an argument. Reading and writing the state, and fetching
the weather or the rain, stay with the caller.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise

from limen_common.reliability import Reliability

from fwi_chain.chain import FwiOutputs, FwiParams, FwiState, advance

__all__ = [
    "ChainDay",
    "ChainPoint",
    "ChainWalk",
    "NoonObservation",
    "catch_up",
    "correct_rain",
    "days_to_walk",
    "rewalk_with_rain",
    "start_is_stale",
    "walk_chain",
    "writable_days",
]


@dataclass(frozen=True, slots=True)
class NoonObservation:
    """The four daily inputs of the chain, read at local noon."""

    temperature_c: float
    relative_humidity_pct: float
    wind_speed_kmh: float
    rain_24h_mm: float


@dataclass(frozen=True, slots=True)
class ChainPoint:
    """A chain as of one day: where a walk resumes from.

    ``chain_days`` counts the days the chain has actually been advanced since
    it last started from the standard codes. It is what tells a settled
    drought code from one still reporting its seed.
    """

    day: date
    state: FwiState
    chain_days: int


@dataclass(frozen=True, slots=True)
class ChainDay:
    """One walked day: the outputs, and the observation that produced them."""

    day: date
    outputs: FwiOutputs
    chain_days: int
    observation: NoonObservation

    @property
    def point(self) -> ChainPoint:
        """This day as the starting point of the next walk."""
        return ChainPoint(day=self.day, state=self.outputs.state, chain_days=self.chain_days)


class ChainWalk(list[ChainDay]):
    """The days a walk produced, and the days of its window it had to skip.

    A list of :class:`ChainDay`, as :func:`walk_chain` always answered, with
    two more things: ``skipped``, the days of the window that had no
    observation (earliest first), and ``window_days``, how many days the
    window had. A chain with many holes still gives a number for every day it
    walked; these say how thin the history behind that number is, the same
    way :class:`fwi_chain.NoonReading` reports the rain hours it missed.

    The window is the days the caller listed, which need not be every
    calendar day. Three more counts keep the observations and the time apart:
    ``advanced_days`` (the days the chain was advanced, ``len(walk)``),
    ``elapsed_days`` (the calendar days from the first day of the window to
    the last, inclusive) and ``omitted``, the calendar days in between that
    the window did not list. ``longest_gap_days`` is the longest run of
    calendar days inside the window on which the chain did not advance,
    skipped or omitted alike.
    """

    __slots__ = ("elapsed_days", "longest_gap_days", "omitted", "skipped", "window_days")

    def __init__(
        self,
        walked: Iterable[ChainDay] = (),
        *,
        skipped: Iterable[date] = (),
        window_days: int = 0,
        omitted: Iterable[date] = (),
        elapsed_days: int | None = None,
        longest_gap_days: int = 0,
    ) -> None:
        super().__init__(walked)
        self.skipped: tuple[date, ...] = tuple(skipped)
        self.window_days: int = window_days
        self.omitted: tuple[date, ...] = tuple(omitted)
        self.elapsed_days: int = (
            window_days + len(self.omitted) if elapsed_days is None else elapsed_days
        )
        self.longest_gap_days: int = longest_gap_days

    @property
    def advanced_days(self) -> int:
        """The days the chain was advanced: the observations walked, not the time elapsed."""
        return len(self)

    @property
    def skipped_share(self) -> float | None:
        """The share (0 to 1) of the window that was skipped; ``None`` for an empty window."""
        if not self.window_days:
            return None
        return len(self.skipped) / self.window_days

    def is_thin(self, max_skipped_share: float) -> bool:
        """Whether more than ``max_skipped_share`` of the window was skipped.

        The limit is the caller's: no share is "too many" in general. An
        empty window is not thin (there was nothing to skip).
        """
        _check_share(max_skipped_share)
        share = self.skipped_share
        return share is not None and share > max_skipped_share

    def reliability(self, max_skipped_share: float) -> Reliability:
        """How far to trust the walk, from the days it could observe.

        The score is the share of the window observed; above
        ``max_skipped_share`` skipped (:meth:`is_thin`) it is halved and the
        reasons say so. Not measured when the window was empty or every day
        of it was skipped: there is no walk to trust.
        """
        _check_share(max_skipped_share)
        share = self.skipped_share
        if share is None:
            return Reliability.not_measured("no day to walk")
        if not self:
            return Reliability.not_measured(f"all {self.window_days} days had no observation")
        observed = 1.0 - share
        reason = f"{len(self.skipped)} of {self.window_days} days skipped for lack of observation"
        if share > max_skipped_share:
            return Reliability.of(
                observed / 2.0,
                reason,
                f"a thin chain: more than {max_skipped_share:.0%} of the days skipped",
            )
        return Reliability.of(observed, reason)

    def __repr__(self) -> str:
        return (
            f"ChainWalk({list.__repr__(self)}, skipped={self.skipped!r}, "
            f"window_days={self.window_days}, omitted={self.omitted!r}, "
            f"elapsed_days={self.elapsed_days}, longest_gap_days={self.longest_gap_days})"
        )


def _check_share(value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"max_skipped_share is a share from 0 to 1, got {value}")


def _check_chronology(days: Sequence[date], *, after: date | None, what: str) -> None:
    """Raise ``ValueError`` unless ``days`` strictly increase, all after ``after``.

    A repeated day would advance the chain twice on one day's weather, and a
    day out of order would advance it backwards in time: both give a number
    with a history that never happened.
    """
    for earlier, later in pairwise(days):
        if later <= earlier:
            kind = "repeated" if later == earlier else "out of order"
            raise ValueError(
                f"{what} must be strictly increasing: {later.isoformat()} is {kind} "
                f"after {earlier.isoformat()}"
            )
    if after is not None and days and days[0] <= after:
        raise ValueError(
            f"the start ({after.isoformat()}) must be strictly before the first of "
            f"{what} ({days[0].isoformat()})"
        )


def _step(
    state: FwiState, day: date, observation: NoonObservation, chain_days: int, params: FwiParams
) -> ChainDay:
    outputs = advance(
        state,
        month=day.month,
        temperature_c=observation.temperature_c,
        relative_humidity_pct=observation.relative_humidity_pct,
        wind_speed_kmh=observation.wind_speed_kmh,
        rain_24h_mm=observation.rain_24h_mm,
        params=params,
    )
    return ChainDay(day=day, outputs=outputs, chain_days=chain_days, observation=observation)


def walk_chain(
    observations: Mapping[date, NoonObservation],
    days: Sequence[date],
    *,
    start: ChainPoint | None,
    params: FwiParams,
    max_gap_days: int,
    require_contiguous: bool = False,
) -> ChainWalk:
    """Walk one chain over ``days``, from ``start`` or from the standard codes.

    ``days`` must strictly increase (no day repeated, none out of order) and
    ``start``, when given, must be strictly before ``days[0]``: anything else
    raises ``ValueError``. ``days`` may leave out calendar days: they are
    counted in the answer's ``omitted`` and ``elapsed_days``, never walked.
    With ``require_contiguous`` a window that leaves one out raises
    ``ValueError`` instead.

    ``start`` is the most recent stored point strictly before ``days[0]``, or
    ``None`` when there is none. A day with no observation is **skipped, not
    zeroed**: inventing a reading would inject a fake drying day that the
    recursion would carry for weeks.

    A ``start`` more than ``max_gap_days`` before ``days[0]`` is discarded and
    the walk restarts from ``params.initial_state`` with ``chain_days`` back
    at zero. Carrying a drought code across weeks of missing weather as if the
    days were consecutive produces a number with no history behind it.

    Days missing *inside* the window are not counted against ``max_gap_days``:
    only the distance from ``start`` is. They are counted in the answer, a
    :class:`ChainWalk`: its ``skipped`` days and ``skipped_share`` say how thin
    the chain is, and :meth:`ChainWalk.reliability` turns them into a score
    against a share the caller sets. They do not restart the chain either,
    however many in a row: ``longest_gap_days`` measures the longest stretch
    the chain was carried without advancing, for the caller to set a limit on.
    """
    _check_chronology(days, after=None if start is None else start.day, what="the days")
    if not days:
        return ChainWalk()
    omitted = [
        earlier + timedelta(days=i)
        for earlier, later in pairwise(days)
        for i in range(1, (later - earlier).days)
    ]
    if require_contiguous and omitted:
        raise ValueError(
            f"the days must be contiguous: {len(omitted)} calendar days left out, "
            f"the first {omitted[0].isoformat()}"
        )
    if start is not None and (days[0] - start.day).days > max_gap_days:
        start = None
    state = start.state if start is not None else params.initial_state
    chain_days = start.chain_days if start is not None else 0

    out: list[ChainDay] = []
    skipped: list[date] = []
    last_advanced = days[0] - timedelta(days=1)
    longest_gap = 0
    for day in days:
        observation = observations.get(day)
        if observation is None:
            skipped.append(day)
            continue
        longest_gap = max(longest_gap, (day - last_advanced).days - 1)
        last_advanced = day
        chain_days += 1
        walked = _step(state, day, observation, chain_days, params)
        out.append(walked)
        state = walked.outputs.state
    longest_gap = max(longest_gap, (days[-1] - last_advanced).days)
    return ChainWalk(
        out,
        skipped=skipped,
        window_days=len(days),
        omitted=omitted,
        elapsed_days=(days[-1] - days[0]).days + 1,
        longest_gap_days=longest_gap,
    )


def days_to_walk(target: date, *, last_day: date | None, max_gap_days: int) -> list[date]:
    """The days to walk to bring a chain up to ``target``, earliest first.

    From the day after ``last_day`` (the last stored day before ``target``),
    so a jump two days ahead does not skip the drying in between, but never
    further back than ``max_gap_days`` before ``target``. With no stored day
    the answer is ``target`` alone. Empty when ``last_day`` is not before
    ``target``.
    """
    first = target
    if last_day is not None:
        first = max(last_day + timedelta(days=1), target - timedelta(days=max_gap_days))
    return [first + timedelta(days=i) for i in range((target - first).days + 1)]


def start_is_stale(start: ChainPoint, day: date, *, max_gap_days: int) -> bool:
    """Whether ``start`` is too old to carry a chain to ``day``.

    True when ``start`` is more than ``max_gap_days`` before ``day``. It is
    the test :func:`walk_chain` applies to ``days[0]``; ask it of the day you
    are walking **to** when the walk does not begin right after ``start``.
    """
    return (day - start.day).days > max_gap_days


def catch_up(
    observations: Mapping[date, NoonObservation],
    target: date,
    *,
    start: ChainPoint | None,
    params: FwiParams,
    max_gap_days: int,
) -> ChainWalk:
    """Bring one chain up to ``target``: the daily update, in one call.

    A ``start`` more than ``max_gap_days`` before ``target`` is discarded, at
    exactly that limit, and ``target`` alone is walked from the standard
    codes. Otherwise every day after ``start`` up to ``target`` is walked, so
    no drying day in between is skipped.

    This is :func:`start_is_stale`, :func:`days_to_walk` and
    :func:`walk_chain` in the order that keeps a stale state from being
    carried: calling ``days_to_walk`` first trims the window to
    ``max_gap_days``, and ``walk_chain`` then measures the gap from the
    trimmed window, so a state up to twice the limit old would pass.
    """
    if start is not None and start_is_stale(start, target, max_gap_days=max_gap_days):
        start = None
    days = days_to_walk(
        target, last_day=None if start is None else start.day, max_gap_days=max_gap_days
    )
    return walk_chain(observations, days, start=start, params=params, max_gap_days=max_gap_days)


def writable_days(walked: Iterable[ChainDay], *, today: date) -> list[ChainDay]:
    """The walked days that may be stored: ``today`` and before.

    A forecast day is worth computing and must never be written. A stored
    forecast would become tomorrow's predecessor, and the operational chain
    would end up recursing on a prediction.
    """
    return [d for d in walked if d.day <= today]


def rewalk_with_rain(
    rows: Sequence[ChainDay],
    start: ChainPoint,
    rain: Mapping[date, float | None],
    *,
    params: FwiParams,
    max_gap_days: int,
) -> list[ChainDay]:
    """Redo ``rows`` from ``start`` with the rain given, in millimetres.

    Each row keeps its temperature, humidity and wind. Its rain becomes
    ``rain[row.day]``; where that is missing or ``None`` the row's own rain
    stays, because a hole in the measurement is not a dry day.

    ``rows`` strictly increase in day order and are all after ``start.day``;
    otherwise ``ValueError``. The walk stops at
    the first row more than ``max_gap_days`` after the one before it: the
    original chain restarted from the standard codes there, and welding it
    would invent its history. ``chain_days`` continues from ``start`` rather
    than being copied from the old rows.
    """
    _check_chronology([row.day for row in rows], after=start.day, what="the rows")
    out: list[ChainDay] = []
    state = start.state
    last = start.day
    chain_days = start.chain_days
    for row in rows:
        if (row.day - last).days > max_gap_days:
            break
        observed = rain.get(row.day)
        old = row.observation
        observation = NoonObservation(
            temperature_c=old.temperature_c,
            relative_humidity_pct=old.relative_humidity_pct,
            wind_speed_kmh=old.wind_speed_kmh,
            rain_24h_mm=old.rain_24h_mm if observed is None else observed,
        )
        chain_days += 1
        walked = _step(state, row.day, observation, chain_days, params)
        out.append(walked)
        state = walked.outputs.state
        last = row.day
    return out


def correct_rain(
    series: Sequence[ChainDay],
    *,
    since: date,
    rain: Mapping[date, float | None],
    params: FwiParams,
    max_gap_days: int,
    weather: Mapping[date, NoonObservation] | None = None,
) -> list[ChainDay]:
    """Redo one chain's stored days from ``since`` on, with the rain given.

    ``series`` is the stored chain in strictly increasing day order (else
    ``ValueError``), reaching back before
    ``since``. The walk restarts from the last row before ``since``; a chain
    born later restarts from its own first row, which is left as it is. Every
    row after that one is redone with :func:`rewalk_with_rain` and returned,
    so the days that follow the corrected ones move with them.

    With ``weather``, a row whose day is in it takes that observation in
    place of its stored one before the rain is applied: analysed noon weather
    replacing the forecast the row was first written with.

    Idempotent: the same series corrected twice with the same rain gives the
    same rows.
    """
    if not series:
        return []
    _check_chronology([row.day for row in series], after=None, what="the series")
    earlier = [row for row in series if row.day < since]
    start = earlier[-1] if earlier else series[0]
    rows = [row for row in series if row.day > start.day]
    if weather is not None:
        rows = [
            row
            if (observation := weather.get(row.day)) is None
            else ChainDay(
                day=row.day,
                outputs=row.outputs,
                chain_days=row.chain_days,
                observation=observation,
            )
            for row in rows
        ]
    return rewalk_with_rain(rows, start.point, rain, params=params, max_gap_days=max_gap_days)
