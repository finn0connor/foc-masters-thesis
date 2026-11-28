"""SEM 5 minute imbalance pricing algorithm: ranking and tagging a ranked set of
balancing actions and pricing it, plus tools built on top (repricing published
ranked sets and price versus NIV curves).
"""

import numpy as np
import pandas as pd

ROUND_VAR = 3
TPAR_VOL = 120  # PAR volume (MW): price is the average of the marginal actions up to this volume.
                # Unchanged 2022-2026 (qpar in the published 5 minute pricing data is always 120 MW or 0)
FLOOR_PRICE = -1000  # Market price floor (EUR/MWh), unchanged 2022-2026

# Market price cap (EUR/MWh), used as PMEA when every action is flagged and the system is
# short. It is reset each year. Dates are when each value first appears as the published
# PMEA in the 5 minute pricing data (SEMO confirmed 19,328 for 2025/26 on 06/10/2025).
IRL_PRICE_CAPS = {  # cap from each time onwards (UTC)
    "2022-02-01 00:00": 11581.37,
    "2022-12-20 00:00": 12533.20,
    "2023-10-06 00:00": 18577.00,
    "2024-10-25 12:00": 18949.00,
    "2025-10-02 11:00": 19328.00,
}
CEILING_PRICE = IRL_PRICE_CAPS[max(IRL_PRICE_CAPS)]  # latest cap
IC_IDS = ["I_NIMOYLE", "I_ROIEWIC"]
# Reliability Options strike price, from each date onwards. Only used to flag high-priced
# interconnector actions, not in the pricing algorithm.
# OUT OF DATE after Oct 2023: the strike price is now set weekly (Mod_08_22) and SEMO's
# indicative value for 22-28 Nov 2026 was 698.24, so the 500 carried forward is wrong.
# Needs the weekly history (SEMO "Strike Price Billing" notices) before relying on it.
IRL_STRIKE_PRICES = {
    "2018-09-01 00:00": 500,
    "2021-10-01 00:00": 739.55,
    "2021-11-01 00:00": 539.01,
    "2021-12-01 00:00": 749.71,
    "2022-01-01 00:00": 697.81,
    "2022-02-01 00:00": 727.70,
    "2022-03-01 00:00": 755.47,
    "2022-04-01 00:00": 882.24,
    "2022-05-01 00:00": 535.92,
    "2022-06-01 00:00": 560.21,
    "2022-07-01 00:00": 620.23,
    "2022-08-01 00:00": 1078.98,
    "2022-09-01 00:00": 1359.45,
    "2022-10-01 00:00": 787.454,
    "2022-11-01 00:00": 668.23,
    "2022-12-01 00:00": 963.25,
    "2023-01-01 00:00": 628.07,
    "2023-02-01 00:00": 500,
    "2023-09-24 00:00": 502.336,
    "2023-10-08 00:00": 500,
}

PUBLISHED_TAG_COLS = ["rank", "PIMB_5min", "PMEA", "TNIV", "TPAR", "tag"]


def price_cap(when=None):
    """Market price cap in force at a given time (default: the latest cap)"""
    if when is None:
        return CEILING_PRICE
    caps = pd.Series(IRL_PRICE_CAPS)
    caps.index = pd.to_datetime(caps.index)
    when = pd.Timestamp(when)
    if when.tzinfo is not None:
        when = when.tz_convert("UTC").tz_localize(None)
    return caps.asof(when) if when >= caps.index[0] else caps.iloc[0]


def _pmea(df, niv):
    """Price of the marginal energy action: most expensive unflagged action when
    short, cheapest when long, or the cap/floor price if all are flagged"""
    unflagged = df[df.flag == 1]
    if unflagged.empty:
        if niv < 0:
            return FLOOR_PRICE
        when = df.index[0] if isinstance(df.index, pd.DatetimeIndex) else None
        return price_cap(when)
    return unflagged.pboa.max() if niv > 0 else unflagged.pboa.min()


def rank_tag_func(df):
    """rank_tag_func ranks and tags a given set of flagged balancing actions in
    the SEM balancing market.

    Parameters
    ----------
    df : DataFrame
        The accepted actions for a single 5 minute period, flagged. Needs pboa,
        qboa, flag and NIV columns

    Returns
    -------
    DataFrame
        Balancing actions ranked, NIV tagged (TNIV), PAR tagged (TPAR), with the
        combined tag and PMEA
    """
    if df.qboa.isnull().all():
        return df

    df = df.drop(columns=[c for c in PUBLISHED_TAG_COLS if c in df.columns])
    index_name = df.index.name
    niv = df.NIV.iloc[0]
    abs_niv = round(abs(niv), ROUND_VAR)

    # Same side modification: actions on the opposite side to the NIV are flagged
    df["flag"] = np.where(df.qboa * df.NIV < 0, 0, df.flag)

    # Ranking: incs above decs, then by price, highest price gets the highest rank
    df["type"] = np.where(df.qboa > 0, 1, -1)
    df = df.sort_values(["type", "pboa"], ascending=False)
    df["rank"] = range(len(df), 0, -1)

    # NIV tagging: take same side actions in merit order (unflagged first) until
    # the NIV is covered, with the last one partially tagged
    if niv > 0:
        df = df.sort_values(["type", "flag", "rank"], ascending=[False, False, True])
    else:
        df = df.sort_values(["type", "flag", "rank"], ascending=[True, False, False])

    same_side = df.qboa * df.NIV >= 0
    df["TNIV"] = np.where(
        (df.qboa.abs().cumsum().round(ROUND_VAR) <= abs_niv) & same_side, 1, np.nan
    )
    df = df.reset_index()

    tagged_vol = round((df.TNIV * df.qboa.abs()).sum(), ROUND_VAR)
    if tagged_vol < abs_niv and ((df.TNIV != 1) & (df.qboa * df.NIV >= 0)).any():
        if df.TNIV.isnull().all():
            df.at[0, "TNIV"] = abs(niv) / abs(df.qboa.iloc[0])
        else:
            last = df.TNIV.last_valid_index()
            if last + 1 < len(df):
                df.at[last + 1, "TNIV"] = (
                    abs(niv) - df.qboa.abs().cumsum()[last]
                ) / abs(df.qboa[last + 1])

    # PAR tagging: of the NIV tagged volume, take the most marginal actions up to
    # min(|NIV|, TPAR_VOL, NIV tagged volume), with the last one partially tagged
    q_tpar = round(min(abs(niv), TPAR_VOL, (df.TNIV * df.qboa.abs()).sum()), ROUND_VAR)
    df = df.sort_values("rank", ascending=niv <= 0)

    tniv_vol = df.TNIV * df.qboa.abs()
    df["TPAR"] = np.where((tniv_vol.cumsum().round(ROUND_VAR) <= q_tpar) & (df.TNIV != 0), 1, np.nan)

    if round((df.TNIV * df.qboa.abs() * df.TPAR).sum(), ROUND_VAR) < q_tpar:
        df["x"] = df.TNIV.fillna(0).astype(bool)
        df = (
            df.sort_values(["TPAR", "x", "rank"], ascending=[False, False, niv <= 0])
            .drop(columns="x")
            .reset_index(drop=True)
        )
        tniv_vol = df.TNIV * df.qboa.abs()

        if df.TPAR.isnull().all():
            df.at[0, "TPAR"] = q_tpar / tniv_vol.iloc[0]
        else:
            last = df.TPAR.last_valid_index()
            if last + 1 < len(df):
                df.at[last + 1, "TPAR"] = (q_tpar - tniv_vol.cumsum()[last]) / tniv_vol[last + 1]

    df["tag"] = df.TNIV * df.TPAR
    df = df.sort_values("rank", ascending=False).set_index(index_name).fillna(0)
    df["PMEA"] = _pmea(df, niv)

    return df.drop(columns="type")


def price_by_tag(df, bid_replace=True):
    """price_by_tag calculates the 5 minute imbalance price from a tagged ranked
    set: the tag-weighted average price of the tagged actions.

    Parameters
    ----------
    df : DataFrame
        Tagged balancing actions for a single 5 minute period, either the
        published ranked set or the output of rank_tag_func
    bid_replace : bool, optional
        Decision to cap action prices at PMEA (above it when short, below it when
        long), by default True

    Returns
    -------
    float
        5 minute imbalance price
    """
    if df.qboa.isnull().all():
        return np.nan

    df = df.copy()
    niv = df.NIV.iloc[0]

    # Published ranked sets carry the TNIV and TPAR tags separately
    if "PIMB_5min" in df:
        df["tag"] = df.TNIV * df.TPAR

    if df.PMEA.isnull().all():
        df["PMEA"] = _pmea(df, niv)

    if bid_replace:
        if niv > 0:
            df["pboa"] = np.where(df.pboa > df.PMEA, df.PMEA, df.pboa)
        elif niv < 0:
            df["pboa"] = np.where(df.pboa < df.PMEA, df.PMEA, df.pboa)

    tot_vol = (df.tag * df.qboa).sum()
    return round((df.tag * df.pboa * df.qboa / tot_vol).sum(), 2)


def reprice(rank_df, retag=True, bid_replace=True):
    """Recalculate the 5 minute price of every period in a ranked set and compare
    it with the published price.

    Parameters
    ----------
    rank_df : DataFrame
        Ranked sets from irl_ranked_set, indexed by period start time
    retag : bool, optional
        Rank and tag the actions with rank_tag_func (True) or price the published
        tags (False), by default True
    bid_replace : bool, optional
        Passed to price_by_tag, by default True

    Returns
    -------
    DataFrame
        Per period NIV, published and recalculated price and PMEA, and the
        difference in price
    """
    rows = {}
    for period, rs in rank_df.dropna(subset=["qboa"]).groupby(level=0):
        tagged = rank_tag_func(rs) if retag else rs
        rows[period] = {
            "NIV": rs.NIV.iloc[0],
            "price_published": rs.PIMB_5min.iloc[0],
            "price_recalculated": price_by_tag(tagged, bid_replace),
            "PMEA_published": rs.PMEA.iloc[0],
            "PMEA_recalculated": tagged.PMEA.iloc[0],
        }

    df = pd.DataFrame.from_dict(rows, orient="index")
    df.index.name = rank_df.index.name
    df["diff"] = (df.price_recalculated - df.price_published).round(2)
    return df


def imbalance_curve(rs, niv_values):
    """Price versus NIV curve for a single 5 minute period: hold the ranked set
    fixed, set the NIV to each value and rerun the pricing algorithm.

    Parameters
    ----------
    rs : DataFrame
        Ranked set for a single 5 minute period
    niv_values : iterable of float
        NIV values (MW) to price. Zero is skipped, as no actions are tagged

    Returns
    -------
    DataFrame
        Price and PMEA for each NIV value
    """
    rs = rs.dropna(subset=["qboa"])
    rows = []
    for niv in niv_values:
        if niv == 0:
            continue
        tagged = rank_tag_func(rs.assign(NIV=niv))
        rows.append({"NIV": niv, "price": price_by_tag(tagged), "PMEA": tagged.PMEA.iloc[0]})
    return pd.DataFrame(rows)


def irl_ro_strike_price_date(datestamp=None, return_df=False):
    """irl_ro_strike_price_date returns the Reliability Options strike price in the
    SEM on a given date.

    Parameters
    ----------
    datestamp : str, optional
        Date to return strike price for in form YYYY-MM-DD, by default today
    return_df : bool, optional
        Return the daily strike price DataFrame instead (True), by default False

    Returns
    -------
    float or DataFrame
        Strike price on the given date, or the daily strike price series
    """
    strike = pd.DataFrame(
        {"PSTRIKE": list(IRL_STRIKE_PRICES.values())},
        index=pd.to_datetime(list(IRL_STRIKE_PRICES.keys())),
    )
    last_day = max(strike.index[-1], pd.Timestamp.today().normalize() + pd.Timedelta(days=1))
    strike = strike.reindex(strike.index.union([last_day])).ffill().resample("D").ffill()

    if return_df:
        return strike

    return strike.PSTRIKE.asof(pd.Timestamp(datestamp or pd.Timestamp.today()))