"""Spike definition, from notebooks/01_rare_event_definition/00_spike_definition.ipynb.

A spike is a period where the PIMB - DA spread is beyond a trailing percentile of the
spread (primary definition: 90-day window, see the spike definition notebook).
"""

import pandas as pd

PIMB = "isem_pimb_act_eur_mwh"
DA = "isem_price_da_act_eur_mwh"
PRIMARY_WINDOW = "90D"
QUANTILES = {"p01": 0.01, "p05": 0.05, "p95": 0.95, "p99": 0.99}


def rolling_thresholds(s, window=PRIMARY_WINDOW, min_days=30):
    # Trailing quantiles over `window`, using only periods before t.
    days = pd.Timedelta(window).days
    r = s.rolling(window, min_periods=int(min(min_days, 0.8 * days) * 48))
    return pd.DataFrame({k: r.quantile(q) for k, q in QUANTILES.items()}).shift(1)


def label_spikes(s, thr):
    # Boolean spike flags; missing where the spread or the threshold is missing.
    out = pd.DataFrame({
        "up_99": s > thr["p99"], "up_95": s > thr["p95"],
        "down_05": s < thr["p05"], "down_01": s < thr["p01"],
    }).astype("boolean")
    out[~(s.notna() & thr["p99"].notna())] = pd.NA
    return out


def spike_labels(df, window=PRIMARY_WINDOW):
    """Spike flags for every period of a master-table frame indexed by time_utc."""
    spread = df[PIMB] - df[DA]
    return label_spikes(spread, rolling_thresholds(spread, window))
