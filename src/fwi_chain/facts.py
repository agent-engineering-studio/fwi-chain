"""The chain's answers as data: what a tool, a report or a model can quote.

Every function returns a plain ``dict`` (JSON-ready) with the numbers, their
units in the key names (``_c``, ``_pct``, ``_kmh``, ``_mm``, ``_days``; the
six codes have no unit), and the rule that goes with every answer:

    A fire weather index is not an alert.

A language model may word these facts; it never computes them. The numbers
come from here, and :func:`fwi_chain.check.check_text` checks a text against
them. Codes and effects are rounded to one decimal, as fire services publish
them; the chain itself keeps every digit.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from fwi_chain.chain import CFFDRS_PARAMS, STANDARD_PARAMS, Constants, FwiParams, FwiState
from fwi_chain.climatology import percentile, quantiles
from fwi_chain.danger import EFFIS_FWI_CLASSES, effis_class
from fwi_chain.explain import INPUTS, explain_change
from fwi_chain.walk import ChainDay, ChainPoint, ChainWalk, NoonObservation, walk_chain

__all__ = [
    "ANSWER_RULES",
    "EFFIS_URL",
    "RULE",
    "Reading",
    "day_facts",
    "distribution_facts",
    "explain_day_facts",
    "observations_from_readings",
    "resume_point",
    "start_params",
    "walk_facts",
    "walk_readings",
    "walk_readings_facts",
]

#: Where the official fire danger of Europe is. Every answer carries it.
EFFIS_URL = "https://forest-fire.emergency.copernicus.eu/"

RULE = (
    "A fire weather index is not an alert and not a forecast of fires: it says how "
    "easily a fire would start and spread in the weather given, not that one will. "
    f"The official fire danger for Europe is published by EFFIS ({EFFIS_URL}); in Italy "
    "the fire danger bulletin is issued by the Dipartimento della Protezione Civile "
    "and by the regions."
)

#: The rules for whoever words an answer from these facts: meant for whoever
#: builds an assistant, or a tool server, on the functions of this module.
#: Give it to the model as its instructions, next to the facts it is to word.
ANSWER_RULES = f"""The Canadian Fire Weather Index chain (Van Wagner 1987): FFMC, DMC, DC, ISI,
BUI and FWI, computed day by day from four noon readings.

Rules for every answer:
- Quote numbers only from the facts (walk_readings_facts, explain_day_facts,
  distribution_facts), with their units: temperature in \u00b0C, humidity in %,
  wind in km/h, rain in mm over the 24 hours before noon. The six codes have
  no unit.
- The codes are recursive: a chain started from the standard codes needs
  weeks of weather before DMC and DC mean anything. When `settled` is false,
  say the chain is still spinning up.
- A day without readings is left out, never filled with zeros: a rain of 0
  is a dry day, not a missing one.
- The classes are the EFFIS fire danger classes: a convention on the number.
  Whether a value is rare in a place is `percentile`, not the class.
- `change` says what moved the index: `carry_over` is the chain's memory,
  each `effect` the FWI points moved by one reading. Do not add causes that
  are not there.
- {RULE} For danger to people, point to the official bulletin and to 112.
- Before answering in words, pass your text and the facts to check_answer.
"""

#: One noon reading: ``(day, temperature_c, relative_humidity_pct,
#: wind_speed_kmh, rain_24h_mm)``, day in ISO 8601, rain over the 24 hours
#: before noon. A value ``None`` means the day was not measured.
Reading = tuple[str, float | None, float | None, float | None, float | None]

#: The FWI each EFFIS class starts at, so a text may quote a boundary.
_CLASS_FROM = {name: lower for lower, name in EFFIS_FWI_CLASSES}


def _r(value: float) -> float:
    return round(value, 1)


def _codes(day: ChainDay) -> dict[str, float]:
    o = day.outputs
    return {
        "ffmc": _r(o.state.ffmc),
        "dmc": _r(o.state.dmc),
        "dc": _r(o.state.dc),
        "isi": _r(o.isi),
        "bui": _r(o.bui),
        "fwi": _r(o.fwi),
    }


def day_facts(
    day: ChainDay,
    *,
    previous: ChainDay | None = None,
    params: FwiParams | None = None,
    month_quantiles: Sequence[float] | None = None,
    spinup_days: int | None = None,
) -> dict[str, Any]:
    """One walked day: the readings, the six codes, the class, and what moved it.

    With ``previous`` (the walked day before) and ``params``, ``change`` says
    what moved the FWI: the chain's memory, and each of the four readings
    (:func:`fwi_chain.explain.explain_change`). With ``month_quantiles`` (the
    21 quantiles of this place and month), ``climatology`` says where the FWI
    falls among them. With ``spinup_days``, ``settled`` is false while the
    chain has walked fewer days than that and is still reporting its seed.
    With ``params``, ``constants`` names the printing the codes were computed
    with: ``"1987"`` (the report) or ``"cffdrs"`` (the 1985 program).
    """
    observation = day.observation
    facts: dict[str, Any] = {
        "day": day.day.isoformat(),
        "observation": {
            "temperature_c": observation.temperature_c,
            "relative_humidity_pct": observation.relative_humidity_pct,
            "wind_speed_kmh": observation.wind_speed_kmh,
            "rain_24h_mm": observation.rain_24h_mm,
        },
        "codes": _codes(day),
        "effis_class": effis_class(day.outputs.fwi),
        "effis_class_from": _CLASS_FROM,
        "chain_days": day.chain_days,
    }
    if params is not None:
        facts["constants"] = params.constants
    if spinup_days is not None:
        facts["settled"] = day.chain_days >= spinup_days
        facts["spinup_days"] = spinup_days
    if previous is not None:
        if params is None:
            raise ValueError("what moved the index needs the params the chain was walked with")
        e = explain_change(previous, day, params=params)
        facts["change"] = {
            "previous_day": previous.day.isoformat(),
            "fwi_previous": _r(e.fwi_yesterday),
            "fwi_change": _r(e.change),
            "carry_over": _r(e.carry_over),
            "weather": _r(e.weather),
            "drivers": [
                {
                    "input": d.input,
                    "previous_" + INPUTS[d.input].rsplit("_", 1)[-1]: d.yesterday,
                    "today_" + INPUTS[d.input].rsplit("_", 1)[-1]: d.today,
                    "effect": _r(d.effect),
                }
                for d in e.drivers
            ],
            "how": (
                "carry_over: the FWI with the previous day's weather again, minus the "
                "previous FWI. Each effect: FWI points moved by that reading alone "
                "(Shapley split of the weather's share; the four add up to `weather`)."
            ),
        }
    if month_quantiles is not None:
        facts["climatology"] = {
            "percentile": _r(percentile(day.outputs.fwi, month_quantiles)),
            "median_fwi": _r(month_quantiles[10]),
            "p90_fwi": _r(month_quantiles[18]),
            "quantile_levels": [50, 90],
            "month": day.day.month,
        }
    facts["rule"] = RULE
    return facts


def walk_facts(
    walked: Sequence[ChainDay],
    *,
    params: FwiParams,
    quantiles_by_month: Mapping[int, Sequence[float]] | None = None,
    spinup_days: int | None = None,
) -> dict[str, Any]:
    """A walked stretch of days: each day, the peak, the rain, and the last day in full.

    ``series`` has one row per walked day. ``last`` is :func:`day_facts` of
    the last day, with what moved it when there is a day before.
    ``constants`` names the printing of the constants the chain was walked with.
    When ``walked`` is a :class:`fwi_chain.ChainWalk` (what :func:`fwi_chain.walk_chain`
    answers), ``skipped_days`` lists the days of its window that had no
    observation and ``skipped_share`` their share of the window: how thin the
    chain is. A plain list has none to report: both are left out.

    Raises ``ValueError`` on an empty walk: no day was walked, and "no fire
    danger" would be a different statement.
    """
    if not walked:
        raise ValueError("no day was walked: the chain needs at least one observation")
    last = walked[-1]
    peak = max(walked, key=lambda d: d.outputs.fwi)
    by_class = Counter(effis_class(d.outputs.fwi) for d in walked)
    q = None if quantiles_by_month is None else quantiles_by_month.get(last.day.month)
    return {
        "first_day": walked[0].day.isoformat(),
        "last_day": last.day.isoformat(),
        "walked_days": len(walked),
        **(
            {
                "skipped_days": [d.isoformat() for d in walked.skipped],
                "skipped_share": _r(walked.skipped_share or 0.0),
            }
            if isinstance(walked, ChainWalk)
            else {}
        ),
        "constants": params.constants,
        "rain_total_mm": _r(sum(d.observation.rain_24h_mm for d in walked)),
        "peak": {
            "day": peak.day.isoformat(),
            "fwi": _r(peak.outputs.fwi),
            "effis_class": effis_class(peak.outputs.fwi),
        },
        "class_days": {name: by_class[name] for _, name in EFFIS_FWI_CLASSES if by_class[name]},
        "series": [
            {
                "day": d.day.isoformat(),
                **_codes(d),
                "effis_class": effis_class(d.outputs.fwi),
                "rain_24h_mm": d.observation.rain_24h_mm,
            }
            for d in walked
        ],
        "last": day_facts(
            last,
            previous=walked[-2] if len(walked) > 1 else None,
            params=params,
            month_quantiles=q,
            spinup_days=spinup_days,
        ),
        "rule": RULE,
    }


def distribution_facts(values: Sequence[float], *, value: float | None = None) -> dict[str, Any]:
    """A list of FWI values as 21 quantiles, and where ``value`` falls among them."""
    q = quantiles(values)
    facts: dict[str, Any] = {
        "values": len(values),
        "quantiles": [_r(x) for x in q],
        "median_fwi": _r(q[10]),
        "p90_fwi": _r(q[18]),
        "quantile_levels": [50, 90, 100],
        "max_fwi": _r(q[20]),
    }
    if value is not None:
        facts["fwi"] = _r(value)
        facts["percentile"] = _r(percentile(value, q))
        facts["effis_class"] = effis_class(value)
    facts["rule"] = RULE
    return facts


def observations_from_readings(readings: Sequence[Sequence[Any]]) -> dict[date, NoonObservation]:
    """Readings as rows (:data:`Reading`) to the observations the chain walks.

    A row with any value ``None`` is a day not measured: it is left out,
    never zeroed (a rain of 0 is a dry day, not a missing one). Raises
    ``ValueError`` on a row that is not five values or a day not in ISO 8601.
    """
    observations: dict[date, NoonObservation] = {}
    for row in readings:
        if len(row) != 5:
            raise ValueError(
                f"a reading is [day, temperature_c, relative_humidity_pct, wind_speed_kmh, "
                f"rain_24h_mm]: {list(row)!r} has {len(row)} values"
            )
        day, t, rh, wind, rain = row
        if None in (t, rh, wind, rain):
            continue  # not measured: the day is skipped, never zeroed
        observations[date.fromisoformat(day)] = NoonObservation(
            float(t), float(rh), float(wind), float(rain)
        )
    return observations


def start_params(
    start_codes: Mapping[str, float] | None = None, constants: Constants = "1987"
) -> FwiParams:
    """The params to walk with: the standard ones, or other start codes.

    ``start_codes``: any of ``ffmc``, ``dmc``, ``dc``, in place of the
    standard 85 / 6 / 15. ``constants``: ``"1987"`` (the report, the default)
    or ``"cffdrs"`` (the 1985 program).
    """
    if not start_codes:
        return CFFDRS_PARAMS if constants == "cffdrs" else STANDARD_PARAMS
    return FwiParams(
        ffmc_start=float(start_codes.get("ffmc", STANDARD_PARAMS.ffmc_start)),
        dmc_start=float(start_codes.get("dmc", STANDARD_PARAMS.dmc_start)),
        dc_start=float(start_codes.get("dc", STANDARD_PARAMS.dc_start)),
        day_length_dmc=STANDARD_PARAMS.day_length_dmc,
        day_length_dc=STANDARD_PARAMS.day_length_dc,
        constants=constants,
    )


def resume_point(resume: Mapping[str, Any] | None) -> ChainPoint | None:
    """A stored point as a mapping ``{day, ffmc, dmc, dc, chain_days}`` to a :class:`ChainPoint`.

    ``None`` or empty gives ``None`` (start from the start codes). Raises
    ``KeyError`` when ``day``, ``ffmc``, ``dmc`` or ``dc`` is missing;
    ``chain_days`` defaults to 0.
    """
    if not resume:
        return None
    return ChainPoint(
        day=date.fromisoformat(resume["day"]),
        state=FwiState(
            ffmc=float(resume["ffmc"]), dmc=float(resume["dmc"]), dc=float(resume["dc"])
        ),
        chain_days=int(resume.get("chain_days", 0)),
    )


def _calendar(readings: Sequence[Sequence[Any]]) -> list[date]:
    """Every day from the first row's day to the last's, rows not measured included."""
    days = [date.fromisoformat(row[0]) for row in readings if len(row) == 5]
    if not days:
        return []
    first, last = min(days), max(days)
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def walk_readings(
    readings: Sequence[Sequence[Any]],
    *,
    resume: Mapping[str, Any] | None = None,
    start_codes: Mapping[str, float] | None = None,
    max_gap_days: int = 7,
    constants: Constants = "1987",
) -> tuple[ChainWalk, FwiParams]:
    """Walk the chain over the days of ``readings`` (rows, :data:`Reading`).

    ``resume``: the stored point to continue from (:func:`resume_point`);
    without it the chain starts from the standard codes, or ``start_codes``
    (:func:`start_params`). Answers the walked days and the params used.

    The window is every calendar day from the first row to the last: a row
    with a value ``None``, or a day with no row, is skipped and counted in
    the walk's ``skipped`` (:class:`fwi_chain.ChainWalk`).
    """
    observations = observations_from_readings(readings)
    params = start_params(start_codes, constants)
    walked = walk_chain(
        observations,
        _calendar(readings),
        start=resume_point(resume),
        params=params,
        max_gap_days=max_gap_days,
    )
    return walked, params


def walk_readings_facts(
    readings: Sequence[Sequence[Any]],
    *,
    resume: Mapping[str, Any] | None = None,
    start_codes: Mapping[str, float] | None = None,
    max_gap_days: int = 7,
    spinup_days: int | None = None,
    constants: Constants = "1987",
) -> dict[str, Any]:
    """The chain over a stretch of days, from the noon readings given, as facts.

    :func:`walk_readings`, then :func:`walk_facts`: every day's codes and
    class, the peak, the rain, and the last day with what moved it. Raises
    ``ValueError`` when no day has readings, or on a malformed reading;
    ``KeyError`` on a ``resume`` missing a field.
    """
    walked, params = walk_readings(
        readings,
        resume=resume,
        start_codes=start_codes,
        max_gap_days=max_gap_days,
        constants=constants,
    )
    return walk_facts(walked, params=params, spinup_days=spinup_days)


def explain_day_facts(
    readings: Sequence[Sequence[Any]],
    day: str | date,
    *,
    resume: Mapping[str, Any] | None = None,
    start_codes: Mapping[str, float] | None = None,
    max_gap_days: int = 7,
    month_values: Sequence[float] | None = None,
    constants: Constants = "1987",
) -> dict[str, Any]:
    """One day of a walked stretch, and what moved its FWI from the day before.

    ``readings``, ``resume``, ``start_codes`` and ``constants`` as in
    :func:`walk_readings`; ``day`` is the day to explain, which must have
    readings. ``month_values``: past FWI values of this place in the same
    month, to say where the day falls among them (its percentile). Answers
    :func:`day_facts` of that day. Raises ``ValueError`` when ``day`` has no
    readings.
    """
    walked, params = walk_readings(
        readings,
        resume=resume,
        start_codes=start_codes,
        max_gap_days=max_gap_days,
        constants=constants,
    )
    wanted = day if isinstance(day, date) else date.fromisoformat(day)
    at = next((i for i, d in enumerate(walked) if d.day == wanted), None)
    if at is None:
        raise ValueError(f"{wanted.isoformat()} has no readings: nothing was computed for it")
    return day_facts(
        walked[at],
        previous=walked[at - 1] if at else None,
        params=params,
        month_quantiles=quantiles(month_values) if month_values else None,
    )
