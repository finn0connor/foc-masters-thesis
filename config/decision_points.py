"""Decision points: when each auction's inputs must be known.

Used by the forecast pulls (database/queries.py) and, later, the model. See
decision_points.md for how the times were chosen and what each dataset has
available at each point.
"""

import pandas as pd

LOCAL_TZ = "Europe/Dublin"

# Trading day D runs 23:00 D-1 to 23:00 D, Irish local time.
# cutoff: 45 min before gate closure, as (day offset from D, Irish local time)
# window: delivery periods the auction covers on day D (None = whole trading day)
DECISION_POINTS = {
    "da":   {"cutoff": (-1, "10:15"), "window": None},                # GC 11:00 D-1
    "ida1": {"cutoff": (-1, "16:45"), "window": None},                # GC 17:30 D-1
    "ida2": {"cutoff": (0, "07:15"), "window": ("11:00", "23:00")},   # GC 08:00 D
    "ida3": {"cutoff": (0, "13:15"), "window": ("17:00", "23:00")},   # GC 14:00 D - verify
}

# F_DatetimeTick time zone, confirmed UTC by the probe (25 Nov 2026)
TICK_TZ = "UTC"

# A forecast version older than this at the cutoff is treated as missing
LOOKBACK = pd.Timedelta(days=3)

# Data publication F_DatetimeTick (UTC)
PUBLICATION_LAG = {
    "isem_cap_ccgt_act_mw": "D+1, 22:00",   # from datetime_tick
    "isem_pimb_act_eur_mwh": "...",                      # check each series once
}
