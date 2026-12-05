# API reference

Everything is importable from the top-level package:

```python
from fwi_chain import (
    advance,
    FwiState,
    FwiOutputs,
    FwiParams,
    STANDARD_PARAMS,
    CFFDRS_PARAMS,
    fine_fuel_moisture_code,
    duff_moisture_code,
    drought_code,
    initial_spread_index,
    buildup_index,
    fire_weather_index,
    # many days (1.1)
    walk_chain,
    days_to_walk,
    writable_days,
    rewalk_with_rain,
    correct_rain,
    NoonObservation,
    ChainPoint,
    ChainDay,
    catch_up,
    start_is_stale,
    ChainWalk,  # the skipped days of a walk (2.1)
    # the DC carried through a winter (2.1)
    overwintered_drought_code,
    overwintered_params,
    DC_FLOOR,
    # the noon reading from hourly weather (1.3)
    noon_reading,
    noon_readings,
    HourlySample,
    NoonReading,
    # climatology (1.1)
    quantiles,
    percentile,
    node_ceiling,
    accumulate_monthly,
    coverage_is_valid,
    QUANTILE_LEVELS,
    # classes and what moved the index (1.2)
    effis_class,
    EFFIS_FWI_CLASSES,
    explain_change,
    Explanation,
    Driver,
)
```

The facts and the text check are in their own modules
(`fwi_chain.facts`, `fwi_chain.check`): see
[Facts, explanation and answer rules](ai.md).

All functions are **pure**: no I/O, no global state, no clock. They are safe to call
from any thread or process. Weather arguments are **keyword-only** and carry their
unit in the name.

---

## The chain

### `advance(state, *, month, temperature_c, relative_humidity_pct, wind_speed_kmh, rain_24h_mm, params) -> FwiOutputs`

Runs **one day** of the chain: yesterday's codes plus today's noon reading.

| Argument | Type | Meaning |
|---|---|---|
| `state` | `FwiState` | yesterday's FFMC, DMC and DC (or `params.initial_state` on day one) |
| `month` | `int` | 1–12. Selects the day-length factors. Raises `ValueError` outside that range |
| `temperature_c` | `float` | noon air temperature, °C |
| `relative_humidity_pct` | `float` | noon relative humidity, %. Values outside 0–100 are clamped |
| `wind_speed_kmh` | `float` | noon 10 m wind speed, km/h. Negative values are treated as 0 |
| `rain_24h_mm` | `float` | rain accumulated over the previous 24 h, mm |
| `params` | `FwiParams` | start-up codes and day-length tables. Usually `STANDARD_PARAMS` |

Returns an `FwiOutputs`.

```python
out = advance(
    state,
    month=7,
    temperature_c=31,
    relative_humidity_pct=22,
    wind_speed_kmh=18,
    rain_24h_mm=0,
    params=STANDARD_PARAMS,
)
state = out.state
```

---

## Data types

All three are `@dataclass(frozen=True, slots=True)`: immutable, hashable, cheap,
and serialisable with `dataclasses.asdict`.

### `FwiState`

The three recursive codes carried from one day to the next.

| Field | Range | Meaning |
|---|---|---|
| `ffmc` | 0–101 | Fine Fuel Moisture Code |
| `dmc` | ≥ 0 | Duff Moisture Code |
| `dc` | ≥ 0 | Drought Code |

### `FwiOutputs`

A day's full result.

| Field | Type | Meaning |
|---|---|---|
| `state` | `FwiState` | today's codes, which become tomorrow's input |
| `isi` | `float` | Initial Spread Index |
| `bui` | `float` | Buildup Index |
| `fwi` | `float` | Fire Weather Index |

### `FwiParams`

What a deployment may choose, as opposed to the constants Van Wagner fixed.

| Field | Type | Meaning |
|---|---|---|
| `ffmc_start` | `float` | FFMC at the start of the season |
| `dmc_start` | `float` | DMC at the start of the season |
| `dc_start` | `float` | DC at the start of the season |
| `day_length_dmc` | `tuple[float, ...]` | 12 monthly DMC day-length factors, **January first** |
| `day_length_dc` | `tuple[float, ...]` | 12 monthly DC day-length adjustments, **January first** |
| `constants` | `"1987"` or `"cffdrs"` | which printing of two constants. Default `"1987"` (since 1.4.0) |

- `initial_state` (property) returns `FwiState(ffmc_start, dmc_start, dc_start)`.
- The constructor raises `ValueError` if a table does not have exactly 12 entries.
  An 11-entry table would otherwise shift the whole year silently. It raises
  `ValueError` too for a `constants` that is neither `"1987"` nor `"cffdrs"`.

**`constants`.** The 1987 report and the FORTRAN program of Van Wagner &
Pickett (1985) print two constants differently:

| | `"1987"`: the report (default) | `"cffdrs"`: the 1985 program |
|---|---|---|
| FFMC scale (Eq. 1, 10, and the ISI) | 147.2 | 147.27723 |
| DMC wetting (Eq. 12) | `exp(5.6348 - P / 43.43)` | `280 / exp(0.023 P)` |

The `cffdrs` R package follows the program. Over its 48-day test series, with
`"1987"` the FWI is at most 0.254 points from cffdrs; with `"cffdrs"` every
code is within 0.006, the rounding of cffdrs's own output. The class is the
same on all 48 days either way ([benchmark](benchmark.md)). Walk one chain
with one printing from start to end: a stored state carries its digits.
The facts (`fwi_chain.facts`) name the printing in `constants`.

### `STANDARD_PARAMS`

Van Wagner's published defaults: start-up codes 85 / 6 / 15 and the day-length
tables for 46°N (Tables 2 and 3 of the 1987 report), with `constants="1987"`.

### `CFFDRS_PARAMS`

`STANDARD_PARAMS` with `constants="cffdrs"`: the same start-up codes and
tables, the constants of the 1985 program. Use it to match cffdrs's digits.

| Month | J | F | M | A | M | J | J | A | S | O | N | D |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `day_length_dmc` | 6.5 | 7.5 | 9.0 | 12.8 | 13.9 | 13.9 | 12.4 | 10.9 | 9.4 | 8.0 | 7.0 | 6.0 |
| `day_length_dc` | −1.6 | −1.6 | −1.6 | 0.9 | 3.8 | 5.8 | 6.4 | 5.0 | 2.4 | 0.4 | −1.6 | −1.6 |

---

## The individual equations

Use these for sensitivity analysis, teaching, or a custom chain. The equation
numbers refer to Van Wagner (1987).

### `fine_fuel_moisture_code(previous, *, temperature_c, relative_humidity_pct, wind_speed_kmh, rain_24h_mm, constants="1987") -> float`

Eqs. 1–10. Returns today's FFMC on the 0–101 scale. Rain at or below 0.5 mm is
intercepted by the canopy and ignored.

### `duff_moisture_code(previous, *, temperature_c, relative_humidity_pct, rain_24h_mm, day_length, constants="1987") -> float`

Eqs. 11–17. `day_length` is the month's factor, e.g. `params.day_length_dmc[month - 1]`.
Rain at or below 1.5 mm is ignored. Below −1.1 °C there is no drying.

### `drought_code(previous, *, temperature_c, rain_24h_mm, day_length) -> float`

Eqs. 18–23. `day_length` is e.g. `params.day_length_dc[month - 1]`. Rain at or below
2.8 mm is ignored. Below −2.8 °C there is no drying.

### `initial_spread_index(ffmc, *, wind_speed_kmh, constants="1987") -> float`

Eqs. 24–26. Expected rate of spread. This is where wind enters the chain.

### `buildup_index(dmc, dc) -> float`

Eqs. 27–28. Total fuel available. Returns `0.0` when both codes are zero (a
saturated landscape), where Eq. 27 would otherwise divide by zero.

### `fire_weather_index(isi, bui) -> float`

Eqs. 29–31. The published index: the intensity of a spreading fire.

```python
from fwi_chain import initial_spread_index, buildup_index, fire_weather_index

isi = initial_spread_index(92.0, wind_speed_kmh=30.0)  # 25.8
bui = buildup_index(dmc=40.0, dc=400.0)  # 64.0
fwi = fire_weather_index(isi, bui)  # 47.2
```

---

## Guarantees

- **No NaN, no negatives.** Under any finite weather, from frost to a 45 °C,
  120 km/h sirocco to a 200 mm cloudburst, all six outputs are finite and ≥ 0,
  and FFMC ≤ 101. This is tested.
- **Deterministic.** The same inputs always give bit-identical outputs.
- **Stable API.** The package follows [Semantic Versioning](https://semver.org/).

### `__version__`

`fwi_chain.__version__` is the installed package version, read from package metadata.

---

## Many days

*New in 1.1.* `advance()` is one day. These walk a chain over many, from a point
you stored, and leave the storing to you. Days are `datetime.date` values you pass
in: nothing reads a clock, so "today" is always an argument.

### Types

| Type | Fields | Meaning |
|---|---|---|
| `NoonObservation` | `temperature_c`, `relative_humidity_pct`, `wind_speed_kmh`, `rain_24h_mm` | the four noon readings of one day |
| `ChainPoint` | `day`, `state`, `chain_days` | a chain as of one day: where a walk resumes from |
| `ChainDay` | `day`, `outputs`, `chain_days`, `observation` | one walked day. `.point` gives it back as a `ChainPoint` |
| `ChainWalk` | a list of `ChainDay`, plus `skipped`, `window_days`, `omitted`, `elapsed_days`, `longest_gap_days` | what `walk_chain` and `catch_up` answer (2.1; the last three 2.2) |

`chain_days` counts the days the chain has been advanced since it last started
from the standard codes. It tells a settled drought code from one still reporting
its seed.

### `walk_chain(observations, days, *, start, params, max_gap_days, require_contiguous=False) -> ChainWalk`

Walks one chain over `days`. `observations` maps a day to its `NoonObservation`;
`start` is the last stored `ChainPoint` before `days[0]`, or `None`.

- A day with no observation is **skipped, not zeroed**.
- A `start` more than `max_gap_days` before `days[0]` is discarded: the walk
  restarts from `params.initial_state` and `chain_days` from zero.
- Days missing inside the window are not counted against `max_gap_days`, but
  they are counted in the answer (below). However long, a gap inside the
  window does not restart the chain: `longest_gap_days` says how long the
  longest one was, for you to set a limit on.
- *Since 2.2*, `days` must strictly increase and `start` must be strictly
  before `days[0]`; a repeated day, a day out of order or a `start` at or
  after the first day raise `ValueError`. Repeating a day advanced its state
  twice; nothing valid changes.
- `days` may leave out calendar days: they are not walked, and they are
  counted in `omitted` and `elapsed_days`. With `require_contiguous=True` a
  window that leaves one out raises `ValueError` instead.

```python
from datetime import date
from fwi_chain import STANDARD_PARAMS, NoonObservation, walk_chain

days = [date(2026, 7, 1), date(2026, 7, 2), date(2026, 7, 3)]
observations = {
    days[0]: NoonObservation(31, 22, 18, 0),
    days[2]: NoonObservation(28, 35, 10, 4.2),  # 2 July is missing: skipped
}
walked = walk_chain(observations, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
resume_from = walked[-1].point  # store this; pass it as `start` next time
```

### `ChainWalk`: how thin the chain is

*New in 2.1.* The answer of `walk_chain` and `catch_up` is still a list of
`ChainDay` (index it, slice it, compare it with a list), with the days it had
to skip:

| Name | Meaning |
|---|---|
| `skipped` | the days of the window with no observation, earliest first |
| `window_days` | how many days the window had |
| `skipped_share` | `len(skipped) / window_days`, or `None` for an empty window |
| `is_thin(max_skipped_share)` | more than that share was skipped |
| `reliability(max_skipped_share)` | a `limen_common.reliability.Reliability`: the share observed, halved when thin; not measured when nothing was walked |
| `advanced_days` | the days the chain was advanced, `len(walked)` (2.2) |
| `elapsed_days` | the calendar days from the first day of the window to the last, inclusive (2.2) |
| `omitted` | the calendar days in between that `days` did not list (2.2) |
| `longest_gap_days` | the longest run of calendar days in the window without an advance, skipped or omitted (2.2) |

`window_days` and `skipped_share` count the days you listed, as in 2.1;
`elapsed_days` and `omitted` count the calendar. For a contiguous window they
agree. The limit is yours: no share of missing days is "too many" in general.

```python
walked.skipped  # (date(2026, 7, 2),)
walked.skipped_share  # 0.333...
walked.reliability(0.2).level  # Level.POOR: thin, against a 20 % limit
```

### `days_to_walk(target, *, last_day, max_gap_days) -> list[date]`

The days to walk to bring a chain up to `target`: from the day after `last_day`,
never further back than `max_gap_days` before `target`. `[target]` when `last_day`
is `None`.

### `catch_up(observations, target, *, start, params, max_gap_days) -> ChainWalk`

*New in 1.2.* The daily update in one call: brings a chain up to `target`. A
`start` more than `max_gap_days` before `target` is discarded, at exactly that
limit, and `target` alone is walked from the standard codes; otherwise every
day after `start` is walked.

Use this instead of calling `days_to_walk` and then `walk_chain` yourself:
that pair trims the window first and measures the gap from the trimmed window,
so a state up to twice the limit old is carried on.

### `overwintered_drought_code(fall_dc, winter_rain_mm, *, carry_over, wetting) -> float`

*New in 2.1.* The DC to start a season with after a winter (Lawson & Armitage
2008, eqs. 2-4; `overwinter_drought_code` in cffdrs), instead of 15. Where the
winter is dry the deep layer never refills, and a season started at 15
under-predicts the DC until the spin-up ends.

- `fall_dc`: the DC on the last day of the previous season;
- `winter_rain_mm`: the precipitation (rain and the water of the snow) since then;
- `carry_over` (`a`) and `wetting` (`b`): fractions from 0 to 1, from Lawson &
  Armitage's table 3. They have **no default**: choose them for your soil and
  winter.

Never below `DC_FLOOR` (15). Raises `ValueError` on impossible inputs, and when
nothing is carried over and nothing wetted.

```python
from fwi_chain import overwintered_drought_code

overwintered_drought_code(300, 110, carry_over=0.75, wetting=0.75)  # 109.47
```

### `overwintered_params(params, *, fall_dc, winter_rain_mm, carry_over, wetting) -> FwiParams`

*New in 2.1.* The start mode: `params` with `dc_start` replaced by the
overwintered DC. Every walk that starts or restarts from `params.initial_state`
starts from it; FFMC and DMC keep their starts, as they recover in days.

```python
params = overwintered_params(
    STANDARD_PARAMS, fall_dc=420, winter_rain_mm=95, carry_over=0.75, wetting=0.75
)
walked = catch_up(observations, target, start=None, params=params, max_gap_days=7)
```

### `start_is_stale(start, day, *, max_gap_days) -> bool`

*New in 1.2.* Whether `start` is more than `max_gap_days` before `day`.

### `writable_days(walked, *, today) -> list[ChainDay]`

The walked days on or before `today`. A forecast day is worth computing and must
never be stored: it would become tomorrow's predecessor.

### `rewalk_with_rain(rows, start, rain, *, params, max_gap_days) -> list[ChainDay]`

Redoes `rows` from `start` with measured rain. `rain` maps a day to millimetres
over the 24 h before its noon reading; a day missing from it, or mapped to `None`,
keeps the row's own rain, because a hole in the measurement is not a dry day.
Temperature, humidity and wind are the rows' own. Stops at the first row more than
`max_gap_days` after the one before it.

### `correct_rain(series, *, since, rain, params, max_gap_days, weather=None) -> list[ChainDay]`

The same, on a stored chain: restarts from the last row before `since` (or from
the chain's first row, if it was born later) and returns every row after it,
redone. With `weather`, a row whose day is in it takes that observation before the
rain is applied. Idempotent.

---

## The noon reading

*New in 1.3.* The chain wants one reading a day, at local solar noon. Weather
usually comes hour by hour; these turn the hours into that reading, and say how
good a reading it is.

### `HourlySample(time, temperature_c=None, relative_humidity_pct=None, wind_speed_kmh=None, rain_mm=None)`

One hour of weather. `None` is "not measured", never zero: a dry hour has
`rain_mm=0.0`. `rain_mm` is the rain of the hour that ends at `time`.

### `noon_reading(samples, day, *, noon_hour, max_hours_from_noon, min_rain_hours) -> NoonReading`

Reads the hour of `day` nearest to `noon_hour` among those with temperature,
humidity and wind (the earlier one on a tie), and sums the rain of the 24 hours
up to it.

| Argument | Meaning |
|---|---|
| `noon_hour` | 0-23, on the samples' own clock. For samples in UTC over Italy, 11 |
| `max_hours_from_noon` | refuse a reading further than this from `noon_hour`; `None` accepts any hour of the day |
| `min_rain_hours` | refuse a reading with fewer than this many of the 24 hours of rain measured; `0` accepts any, and missing hours then count as dry |

The last two have **no default**: how much to accept is a choice.

| Field of `NoonReading` | Meaning |
|---|---|
| `observation` | the `NoonObservation`, or `None` when refused |
| `refused` | `None`, or `"no reading"`, `"too far from noon"`, `"too few hours of rain"` |
| `time`, `hours_from_noon` | the hour read, and its distance from `noon_hour` |
| `rain_hours`, `rain_hours_missing` | hours of rain measured, and not measured, in the 24 |
| `rain_measured_mm` | the rain of the measured hours: with hours missing, a lower bound |

```python
from fwi_chain import noon_readings, walk_chain, STANDARD_PARAMS

readings = noon_readings(samples, days, noon_hour=11, max_hours_from_noon=2, min_rain_hours=20)
observations = {d: r.observation for d, r in readings.items() if r.observation}
walked = walk_chain(observations, days, start=None, params=STANDARD_PARAMS, max_gap_days=7)
skipped = {d: r.refused for d, r in readings.items() if r.refused}  # say why, do not zero
```

### `noon_readings(samples, days, *, noon_hour, max_hours_from_noon, min_rain_hours) -> dict[date, NoonReading]`

The same for many days, reading the samples once.

---

## Climatology

*New in 1.1.* Where an FWI falls in the distribution of its place and its month.

### `QUANTILE_LEVELS`

`(0.0, 5.0, …, 100.0)`: the 21 levels every function here uses.

### `quantiles(values) -> list[float]`

The 21 quantiles of `values`, linearly interpolated between ranks. Raises
`ValueError` on an empty sequence.

### `percentile(value, q) -> float`

The percentile (0–100) of `value` among the 21 quantiles `q`. 0 or 100 outside the
distribution. On a flat stretch, such as a winter month with many days at FWI 0,
it returns the centre of the stretch.

```python
from fwi_chain import percentile, quantiles

q = quantiles(august_fwi_values)  # years of 1–31 August, for one place
percentile(41.0, q)  # e.g. 92.5: a rare day here
```

### `node_ceiling(per_month, *, quantile, months, minimum, maximum) -> float | None`

A place's "full" FWI: the mean over `months` of the monthly quantile at level
`quantile`, kept between `minimum` and `maximum`. `per_month` maps a month (1–12)
to its 21 quantiles. `None` when none of `months` has them.

### `accumulate_monthly(observations, days, per_month, *, state, days_walked, params, spinup_days) -> tuple[FwiState, int]`

Advances the chain over `days` and **appends** each day's FWI to
`per_month[month]`, a dict you own. Returns the new state and day count, to pass
back in for the next stretch. The first `spinup_days` walked days move the chain
but stay out of the distribution.

### `coverage_is_valid(observed, days, *, max_gap_days, min_fraction=0.95) -> bool`

Whether a stretch of days has enough observations to enter a climatology: at least
`min_fraction` of them, and no run of missing days longer than `max_gap_days`.

---

## Danger classes

*New in 1.2.*

### `effis_class(fwi) -> str`

The fire danger class EFFIS maps an FWI in: `"low"`, `"moderate"`, `"high"`,
`"very high"`, `"extreme"`, `"very extreme"`. A boundary belongs to the class
above it. Raises `ValueError` for a negative or non-finite FWI.

### `EFFIS_FWI_CLASSES`

`((0.0, "low"), (11.2, "moderate"), (21.3, "high"), (38.0, "very high"),
(50.0, "extreme"), (70.0, "very extreme"))`: each class with the FWI it starts
at, as EFFIS publishes them.

---

## What moved the index

*New in 1.2.*

### `explain_change(previous, today, *, params) -> Explanation`

Takes apart the difference between the FWI of two consecutive walked days.

| Field of `Explanation` | Meaning |
|---|---|
| `fwi_yesterday`, `fwi_today`, `change` | the two values and their difference |
| `carry_over` | what the chain's memory alone did: today with yesterday's weather again |
| `weather` | what the change in the weather did; `change == carry_over + weather` |
| `drivers` | four `Driver(input, yesterday, today, effect)`, largest effect first; the effects add up to `weather` |

See [Facts, explanation and answer rules](ai.md) for how the split is made.
