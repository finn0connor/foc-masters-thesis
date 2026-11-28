"""Load SEM imbalance market data from the thesis-data folder.

File-based replacements for the bm_public query functions, returning the same
DataFrames so the imbalance notebooks run without database access:

    30 minute settlement price and NIV   processed/master.parquet
    5 minute price, PMEA, backup price   individual_csvs/5_min/imbalance_pricing.csv
    ranked sets                          individual_csvs/5_min/ranked_sets/ranked_set_YYYY_MM.csv

start and end are Irish local time strings, e.g. "2026-01-01", and select
periods in [start, end). Results are indexed in Irish local time (time_IST) by
default, or in UTC (time_UTC) with local_time=False.

Units: SEMO publishes NIV and action volumes (qboa) as MWh per 5 minute period.
They are multiplied by 12 here to give MW, as the database queries did.
"""

import datetime as dt
from functools import lru_cache

import numpy as np
import pandas as pd
from IPython.display import display

from config.paths import PROCESSED_DIR, RAW_5MIN_DIR
from src.pricing_mechanism import IC_IDS, irl_ro_strike_price_date

FIVE_MIN_DIR = RAW_5MIN_DIR
RANKED_SET_DIR = FIVE_MIN_DIR / "ranked_sets"
MWH_PER_5MIN_TO_MW = 12

TZ_DEF = {
    "Europe/Dublin": "IST",
    "Europe/London": "IST",
    "Europe/Berlin": "CET",
    "Japan": "JST",
}

# Raw ranked set column -> name used by the pricing code
RANKED_SET_RENAME = {
    "so_flag": "FSO",
    "non_marginal_flag": "FNM",
    "imbalance_price_flag": "flag",
    "net_imbalance_volume": "NIV",
    "net_imbalance_volume_tag": "TNIV",
    "price_average_reference_tag": "TPAR",
    "imbalance_price_tag": "tag",
}
RANKED_SET_NUMERIC_COLS = ["pboa", "qboa", "rank", "FSO", "FNM", "flag", "NIV", "TNIV", "TPAR", "tag"]


# ============================================================================
# Time helpers
# ============================================================================
def default_end():
    return (dt.date.today() + dt.timedelta(days=1)).strftime("%Y-%m-%d")


def local_to_utc(t):
    """Irish local time to naive UTC timestamp"""
    return pd.Timestamp(t, tz="Europe/Dublin").tz_convert("UTC").tz_localize(None)


def convert_tz(df, tz_from="UTC", tz_to="Europe/Dublin"):
    """convert_tz converts the datetime index of a DataFrame from one timezone
    to another, by default UTC to IST, and renames the index time_<TZ>"""
    df.index = (
        pd.to_datetime(df.index)
        .tz_localize(tz_from, ambiguous="infer")
        .tz_convert(tz_to)
        .tz_localize(None)
    )
    df.index.name = "time_" + TZ_DEF.get(tz_to, tz_to.replace("/", "_"))
    return df


def load_window(df, start, end, local_time=True):
    """Cut a naive-UTC-indexed DataFrame to [start, end), with start and end given
    in Irish local time, optionally converting the index to local time"""
    out = df[(df.index >= local_to_utc(start)) & (df.index < local_to_utc(end))].copy()
    out.index.name = "time_UTC"
    return convert_tz(out) if local_time else out


def summarise(df, freq, name, start, end):
    """Print row counts against the expected number of periods between start and
    end (local time), missing timestamps, null counts and descriptive statistics"""
    expected = pd.date_range(
        start, end, freq=freq, tz="Europe/Dublin", inclusive="left"
    ).tz_localize(None)
    missing = expected.difference(df.index)

    print(f"{name}: {start} to {end}")
    print(f"  Rows: {len(df)} (expected {len(expected)} at {freq} resolution)")
    print(f"  Missing timestamps: {len(missing)}")
    if len(missing):
        shown = ", ".join(str(t) for t in missing[:10])
        print(f"  {shown}{' ...' if len(missing) > 10 else ''}")
    nulls = df.isnull().sum()
    print("  Null values per column: " + ", ".join(f"{c}={n}" for c, n in nulls.items()))
    display(df.describe().T.round(2))


# ============================================================================
# Cached file readers (each file is read once per session)
# ============================================================================
def _utc_index(values):
    idx = pd.DatetimeIndex(pd.to_datetime(values))
    return idx.tz_convert("UTC").tz_localize(None) if idx.tz is not None else idx


@lru_cache(maxsize=1)
def _settlement():
    df = pd.read_parquet(
        PROCESSED_DIR / "master.parquet",
        columns=["time_utc", "isem_niv_act_mwh", "isem_pimb_act_eur_mwh"],
    )
    df.index = _utc_index(df.pop("time_utc"))
    df = df.rename(columns={"isem_niv_act_mwh": "NIV", "isem_pimb_act_eur_mwh": "PIMB"})
    df["NIV"] = df.NIV * MWH_PER_5MIN_TO_MW
    return df.dropna(how="all")


@lru_cache(maxsize=1)
def _pricing():
    df = pd.read_csv(
        FIVE_MIN_DIR / "imbalance_pricing.csv",
        usecols=["time_utc", "imbalance_price", "pmea", "market_backup_price"],
    )
    df.index = _utc_index(df.pop("time_utc"))
    return df.rename(columns={"imbalance_price": "PIMB_5min", "pmea": "PMEA"}).sort_index()


@lru_cache(maxsize=24)
def _ranked_set_month(year, month):
    path = RANKED_SET_DIR / f"ranked_set_{year}_{month:02d}.csv"
    if not path.exists():
        return pd.DataFrame()
    raw = pd.read_csv(path)

    # Each action is repeated once per system constraint it was taken for:
    # collapse to one row per action and keep the constraints as a list
    keys = ["time_utc", "resource_name", "pboa", "qboa", "rank", *RANKED_SET_RENAME]
    action = raw.groupby(keys, dropna=False, sort=False).ngroup()
    first = ~action.duplicated()

    df = raw.loc[first, keys + ["participant_name"]].set_axis(action[first].to_numpy())
    df["emergency_flag"] = raw.emergency_flag.groupby(action).max()
    pairs = pd.DataFrame({"action": action, "c": raw.constraint_id}).dropna().drop_duplicates()
    df["constraints"] = pairs.groupby("action").c.agg(";".join)
    df["constraints"] = df.constraints.fillna("")
    df = df.rename(columns=RANKED_SET_RENAME).reset_index(drop=True)
    df["qboa"] = df.qboa * MWH_PER_5MIN_TO_MW
    df["NIV"] = df.NIV * MWH_PER_5MIN_TO_MW
    df[RANKED_SET_NUMERIC_COLS] = df[RANKED_SET_NUMERIC_COLS].astype(float)
    df.index = _utc_index(df.pop("time_utc"))
    return df


# ============================================================================
# Data functions (same outputs as the bm_public queries)
# ============================================================================
def irl_imb_settle_price(start, end=None, local_time=True):
    """30 minute NIV (MW) and imbalance settlement price PIMB (EUR/MWh)"""
    return load_window(_settlement(), start, end or default_end(), local_time)


def irl_imb_price(start, end=None, PMEA=True, local_time=True):
    """5 minute imbalance price PIMB_5min and PMEA (EUR/MWh)"""
    cols = ["PIMB_5min", "PMEA"] if PMEA else ["PIMB_5min"]
    return load_window(_pricing()[cols], start, end or default_end(), local_time)


def irl_imb_backup_price(start, end=None, local_time=True):
    """30 minute market backup price (EUR/MWh)"""
    df = load_window(_pricing()[["market_backup_price"]], start, end or default_end(), local_time=False)
    df = df.rename(columns={"market_backup_price": "backup_price"}).resample("30min").mean()
    return convert_tz(df) if local_time else df


def previous_imb_prices(imb_price, settle, sort=True):
    """For each 30 minute settlement period starting at t, the six 5 minute prices
    and PMEAs from [t - 30 minutes, t), plus the previous period's NIV and PIMB.

    Parameters
    ----------
    imb_price : DataFrame
        5 minute PIMB_5min and PMEA, UTC index
    settle : DataFrame
        30 minute NIV and PIMB, UTC index
    sort : bool, optional
        Sort the six 5 minute values into ascending order (True) or keep them in
        time order (False), by default True

    Returns
    -------
    DataFrame
        30 minute lagged price features, UTC index
    """
    pimb = imb_price.assign(
        period=imb_price.index.floor("30min") + pd.Timedelta(minutes=30),
        slot=(imb_price.index.minute % 30) // 5,
    )

    blocks = []
    for col in ["PIMB_5min", "PMEA"]:
        wide = pimb.pivot_table(index="period", columns="slot", values=col).reindex(columns=range(6))
        if sort:
            wide = pd.DataFrame(np.sort(wide.values, axis=1), index=wide.index)
        wide.columns = [f"prev_{col}_{i}" for i in range(6)]
        blocks.append(wide)

    blocks.append(settle[["NIV", "PIMB"]].shift(freq="30min").add_prefix("prev_"))

    df = pd.concat(blocks, axis=1)
    df.index.name = "time_UTC"
    return df


def irl_get_previous_imb_prices(start, end=None, sort=True, local_time=True):
    """For each 30 minute settlement period, the six 5 minute prices and PMEAs of
    the half hour BEFORE it, plus the previous period's NIV and settlement price"""
    end = end or default_end()
    pull_start = (pd.to_datetime(start) - pd.Timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")

    df = previous_imb_prices(
        irl_imb_price(pull_start, end, local_time=False),
        irl_imb_settle_price(pull_start, end, local_time=False),
        sort=sort,
    )
    return load_window(df, start, end, local_time=local_time)


def irl_ranked_set(start, end=None, unit_dec=True, local_time=True):
    """5 minute ranked sets between the given dates, merged with the 5 minute
    imbalance price.

    One row per accepted balancing action: pboa (EUR/MWh), qboa (MW), rank, the
    system operator (FSO), non-marginal (FNM) and price-setting (flag) flags, NIV
    (MW), the published tags (TNIV, TPAR, tag), and the system constraints the
    action was taken for (constraints, ';'-separated).

    unit_dec adds a Name column. There is no unit list in the data folder yet, so
    Name is the resource name.
    """
    end = end or default_end()
    lo, hi = local_to_utc(start), local_to_utc(end)

    months = pd.period_range(lo.to_period("M"), (hi - pd.Timedelta(minutes=5)).to_period("M"), freq="M")
    frames = [_ranked_set_month(m.year, m.month) for m in months]
    frames = [f[(f.index >= lo) & (f.index < hi)] for f in frames if len(f)]
    if not frames:
        return pd.DataFrame()

    df = pd.concat(frames)
    if unit_dec:
        df.insert(1, "Name", df.resource_name)

    df.index.name = "time_UTC"
    df = df.reset_index().sort_values(["time_UTC", "rank"], ascending=False).set_index("time_UTC")

    if local_time:
        df = convert_tz(df)

    price = irl_imb_price(start, end, local_time=local_time)
    return df.merge(price, how="outer", left_index=True, right_index=True, sort=False)


def irl_identify_high_ic_bids(start, end=None, local_time=True):
    """Flag the 30 minute settlement periods where an interconnector action priced
    above the Reliability Options strike price was in the ranked set.

    Returns n_5min_ic_above_strike (count of 5 minute periods) and the flag
    ic_above_strike.
    """
    rs = irl_ranked_set(start, end, unit_dec=False, local_time=False).dropna(subset=["resource_name"])
    strike = irl_ro_strike_price_date(return_df=True).PSTRIKE.reindex(rs.index, method="ffill")

    high = rs.resource_name.isin(IC_IDS) & (rs.pboa > strike.values)
    df = high.groupby(level=0).any().resample("30min").sum().to_frame("n_5min_ic_above_strike")
    df["ic_above_strike"] = df.n_5min_ic_above_strike > 0

    if local_time:
        df = convert_tz(df)

    return df
