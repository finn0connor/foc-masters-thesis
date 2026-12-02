"""Naive forecasts of the imbalance price (PIMB) at each decision point.

Every forecast uses only data published before the decision time of the trading
day it is for (config/decision_points.py). The frame passed in is the master table
indexed by time_utc. Each function returns a Series on the same index, with NaN
outside the periods that decision point covers.

Forecasts:
  same_slot   PIMB for the same period on the most recent day already published
  week_ago    PIMB for the same period one week earlier (or more, if not yet published)
  auction     the latest auction price already cleared for that period:
                DA point   -> DA price for the same period of D-1
                IDA1 point -> DA price for the period
                IDA2 point -> IDA1 price for the period
                IDA3 point -> IDA2 price for the period
"""

import numpy as np
import pandas as pd

from config.decision_points import DECISION_POINTS, LOCAL_TZ

PIMB = "isem_pimb_act_eur_mwh"

# How long after the end of a period its PIMB is in the database. Not yet checked
# (decision_points.md). A day is a safe assumption; shorten it once checked.
PIMB_PUBLICATION_LAG = pd.Timedelta(days=1)

# Latest auction cleared before each decision point: (price column, days back)
LATEST_AUCTION = {
    "da": ("isem_price_da_act_eur_mwh", 1),     # DA for D has not cleared yet; use D-1
    "ida1": ("isem_price_da_act_eur_mwh", 0),
    "ida2": ("isem_price_ida1_act_eur_mwh", 0),
    "ida3": ("isem_price_ida2_act_eur_mwh", 0),
}
DAY = pd.Timedelta(days=1)


# ----------------------------------------------------------------------------- timing
def trading_day(index):
    """Trading day of each period (23:00 D-1 to 23:00 D, Irish time), as a naive date."""
    local = index.tz_convert(LOCAL_TZ)
    return (local + pd.Timedelta(hours=1)).tz_localize(None).normalize()


def decision_time(index, dp):
    """Decision time (UTC) of `dp` for the trading day of each period."""
    offset, hhmm = DECISION_POINTS[dp]["cutoff"]
    local = trading_day(index) + pd.Timedelta(days=offset) + pd.Timedelta(hhmm + ":00")
    return local.tz_localize(LOCAL_TZ, ambiguous="NaT", nonexistent="shift_forward").tz_convert("UTC")


def in_window(index, dp):
    """True for the periods the auction at `dp` covers (whole day, or the IDA2/IDA3 window)."""
    window = DECISION_POINTS[dp]["window"]
    if window is None:
        return np.ones(len(index), dtype=bool)
    local = index.tz_convert(LOCAL_TZ)
    minutes = local.hour * 60 + local.minute
    start, end = (int(t[:2]) * 60 + int(t[3:]) for t in window)
    return (minutes >= start) & (minutes < end)


def days_back_needed(index, dp, lag=PIMB_PUBLICATION_LAG):
    """Smallest whole number of days k >= 1 such that the same period k days earlier
    was published before the decision time: t - k days + 30 min + lag <= decision time."""
    ready = index + pd.Timedelta(minutes=30) + lag - decision_time(index, dp)
    return np.maximum(1, np.ceil(ready / DAY)).astype(int)


def _shifted(series, index, k):
    """Value of `series` k days (48 periods of 30 min) before each period in index."""
    k = np.asarray(k)
    out = np.full(len(index), np.nan)
    for days in np.unique(k):
        rows = k == days
        out[rows] = series.reindex(index[rows] - days * DAY).to_numpy()
    return pd.Series(out, index=index)


def _mask(forecast, dp):
    return forecast.where(in_window(forecast.index, dp))


# ----------------------------------------------------------------------------- forecasts
def same_slot(df, dp, lag=PIMB_PUBLICATION_LAG):
    k = days_back_needed(df.index, dp, lag)
    return _mask(_shifted(df[PIMB], df.index, k), dp)


def week_ago(df, dp, lag=PIMB_PUBLICATION_LAG):
    k = np.maximum(7, days_back_needed(df.index, dp, lag))
    return _mask(_shifted(df[PIMB], df.index, k), dp)


def auction(df, dp):
    col, days = LATEST_AUCTION[dp]
    return _mask(_shifted(df[col], df.index, np.full(len(df), days)), dp)


NAIVE_MODELS = {"same_slot": same_slot, "week_ago": week_ago, "auction": auction}


def naive_forecasts(df, dp):
    """All naive forecasts for one decision point, as a DataFrame (one column per model)."""
    return pd.DataFrame({name: f(df, dp) for name, f in NAIVE_MODELS.items()})
