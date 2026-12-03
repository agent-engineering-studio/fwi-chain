"""Carrying the Drought Code through a winter (Lawson & Armitage 2008).

Every restart of the chain sets DC back to 15, the code of a soil soaked by
the snowmelt. Where the winter is dry (southern Italy, much of the
Mediterranean) the deep layer the DC tracks never fills up, and a season
started at 15 under-predicts the DC for weeks, until the spin-up ends.

The standard method (Lawson & Armitage 2008, Weather Guide for the CFFDRS,
eqs. 2-4; after Turner & Lawson 1978 and Van Wagner 1985) takes the DC at
the end of the previous season, turns it into the moisture it stands for,
keeps a fraction of it, adds a fraction of the winter precipitation, and
turns the sum back into a DC:

* ``Qf = 800 · exp(-DCf / 400)``: the moisture equivalent of the fall DC;
* ``Qs = a · Qf + b · 3.94 · Pw``: the spring moisture equivalent;
* ``DCs = 400 · ln(800 / Qs)``, never below 15.

``a`` (carry-over) and ``b`` (wetting efficiency) depend on the soil and on
how the winter precipitation fell; Lawson & Armitage tabulate them. They are
arguments with no default here: a value chosen silently would be a hidden
calibration. The same formula is ``overwinter_drought_code`` in the cffdrs R
package, and its published examples are the tests of this module.

Nothing here reads a clock or a file: the fall DC, the winter precipitation
and the two fractions come from the caller.
"""

from __future__ import annotations

import math
from dataclasses import replace

from fwi_chain.chain import FwiParams

__all__ = ["DC_FLOOR", "overwintered_drought_code", "overwintered_params"]

DC_FLOOR = 15.0
"""The lowest start-up DC: a soil at field capacity, as after a full recharge."""


def _fraction(name: str, value: float) -> float:
    if not (math.isfinite(value) and 0.0 <= value <= 1.0):
        raise ValueError(f"{name} is a fraction from 0 to 1, got {value}")
    return value


def overwintered_drought_code(
    fall_dc: float,
    winter_rain_mm: float,
    *,
    carry_over: float,
    wetting: float,
) -> float:
    """The DC to start a season with, from the last one and the winter between.

    ``fall_dc`` is the DC on the last day of the previous season,
    ``winter_rain_mm`` the precipitation (rain and the water of the snow)
    from that day to the start of this season. ``carry_over`` (``a``) is the
    fraction of the fall moisture still there in spring, ``wetting`` (``b``)
    the fraction of the winter precipitation that reaches the layer: both from
    0 to 1, from Lawson & Armitage (2008), table 3.

    The answer is never below :data:`DC_FLOOR`: a winter wet enough refills
    the layer and the season starts as from the standard codes.

    Raises ``ValueError`` on a negative or non-finite DC or precipitation, on
    a fraction outside 0-1, and when the spring moisture is zero (nothing
    carried over and nothing wetted): the formula has no answer there, and
    inventing one would hide the inputs' mistake.
    """
    if not (math.isfinite(fall_dc) and fall_dc >= 0.0):
        raise ValueError(f"a DC is a finite number from 0 up, got {fall_dc}")
    if not (math.isfinite(winter_rain_mm) and winter_rain_mm >= 0.0):
        raise ValueError(
            f"winter precipitation is a finite number of mm from 0 up, got {winter_rain_mm}"
        )
    a = _fraction("carry_over", carry_over)
    b = _fraction("wetting", wetting)
    fall_moisture = 800.0 * math.exp(-fall_dc / 400.0)  # Eq. 3
    spring_moisture = a * fall_moisture + b * 3.94 * winter_rain_mm  # Eq. 2
    if spring_moisture <= 0.0:
        raise ValueError(
            "no moisture carried over and none wetted (carry_over = 0, and wetting or "
            "winter precipitation = 0): the overwintered DC is undefined"
        )
    return max(DC_FLOOR, 400.0 * math.log(800.0 / spring_moisture))  # Eq. 4


def overwintered_params(
    params: FwiParams,
    *,
    fall_dc: float,
    winter_rain_mm: float,
    carry_over: float,
    wetting: float,
) -> FwiParams:
    """``params`` with the DC start replaced by the overwintered DC.

    The start mode for a season after a winter: every walk that starts or
    restarts from ``params.initial_state`` (:func:`fwi_chain.walk_chain`,
    :func:`fwi_chain.catch_up`) starts from it. FFMC and DMC keep their
    starts: they recover in days, the DC in weeks. Arguments as in
    :func:`overwintered_drought_code`.
    """
    dc = overwintered_drought_code(fall_dc, winter_rain_mm, carry_over=carry_over, wetting=wetting)
    return replace(params, dc_start=dc)
