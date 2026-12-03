"""The fire danger class of an FWI, as EFFIS maps it.

The table and the function live in :mod:`limen_common.danger`, one copy for
every Limen library; they are re-exported here under the names fwi-chain has
always had, with the same labels and the same boundaries.

The European Forest Fire Information System colours its fire danger maps in
six classes, the same for every country. The boundaries are the ones EFFIS
publishes in its technical background, "Fire danger forecast"
(https://forest-fire.emergency.copernicus.eu/about-effis/technical-background/fire-danger-forecast,
read on 2026-11-28); "very extreme" was added in June 2021. A boundary
belongs to the class above it: 11.2 is "moderate".

A class is a convention about a number, not a measurement: the same FWI is an
ordinary summer day in one place and a rare one in another. For that, see
:mod:`fwi_chain.climatology`.
"""

from __future__ import annotations

from limen_common.danger import EFFIS_FWI_CLASSES, effis_class

__all__ = ["EFFIS_FWI_CLASSES", "effis_class"]
