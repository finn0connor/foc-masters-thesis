"""Catalog of the Python functions that load and format thesis data.

The datasets underneath, with their dim_ids and queries, are in
config/sources.csv (checked by src/data_sources.py). This file covers the step
after that: the functions that turn those datasets into model inputs, so a
later live deployment knows what to re-implement on top of a live pull.

    python -m src.data_functions            # print the catalog and check its sources
    python -m src.data_functions --model    # only the feeds marked model_input

role is "load" when the function reads a dataset directly, and "format" when
it only reshapes the output of other functions. sources are dataset names in
config/sources.csv. model_input marks a feed the deployed model would have to
keep receiving.
"""

import argparse

from src.data_sources import load_sources

# One dict per function. Copy a row when adding one.
FUNCTIONS = [
    # ---------------------------------------------------------------- loads
    {
        "name": "irl_imb_settle_price",
        "role": "load",
        "grain": "30min",
        "columns": {"NIV": "MW", "PIMB": "EUR/MWh"},
        "format": "SEMO publishes NIV as MWh per 5 minute period; multiply by 12 to get MW. "
                  "Window is [start, end) in Irish local time.",
        "python": "src.imbalance_data.irl_imb_settle_price",
        "sources": ["isem_niv_act_mwh", "isem_pimb_act_eur_mwh"],
        "model_input": False,
    },
    {
        "name": "irl_imb_price",
        "role": "load",
        "grain": "5min",
        "columns": {"PIMB_5min": "EUR/MWh", "PMEA": "EUR/MWh"},
        "format": "Rename imbalance_price to PIMB_5min and pmea to PMEA.",
        "python": "src.imbalance_data.irl_imb_price",
        "sources": ["imbalance_pricing"],
        "model_input": False,
    },
    {
        "name": "irl_ranked_set",
        "role": "load",
        "grain": "5min",
        "columns": {
            "resource_name": "unit",
            "pboa": "EUR/MWh",
            "qboa": "MW",
            "rank": "",
            "FSO": "flag",
            "FNM": "flag",
            "flag": "price-setting flag",
            "NIV": "MW",
            "TNIV": "tag",
            "TPAR": "tag",
            "tag": "tag",
            "constraints": "constraint ids, ';'-separated",
        },
        "format": "One row per accepted balancing action. qboa and NIV are MWh per 5 minutes "
                  "at source; multiply by 12 to get MW. Collapse repeated constraint rows "
                  "into one constraints list.",
        "python": "src.imbalance_data.irl_ranked_set",
        "sources": ["ranked_set"],
        "model_input": False,
    },
    {
        "name": "irl_ro_strike_price",
        "role": "load",
        "grain": "weekly",
        "columns": {"PSTRIKE": "EUR/MWh"},
        "format": "Reliability Options strike price, hardcoded in IRL_STRIKE_PRICES. Stops being "
                  "reliable after Oct 2023 (Mod_08_22 made it weekly). A live deployment needs "
                  "the SEMO strike-price series, which is not pulled yet.",
        "python": "src.pricing_mechanism.irl_ro_strike_price_date",
        "sources": [],
        "model_input": False,
    },
    {
        "name": "build_master",
        "role": "format",
        "grain": "30min",
        "columns": {"every dataset with status use": "see master_columns.csv"},
        "format": "Cleaning rules from config/datasets.py, 15 min averaged to 30 min, hourly "
                  "spread onto both half-hours, daily and weekly carried forward, all joined "
                  "on one UTC timeline.",
        "python": "src.data_prep.build_master",
        "sources": [],
        "model_input": False,
    },
    # -------------------------------------------------------------- formats
    {
        "name": "irl_imb_backup_price",
        "role": "format",
        "grain": "30min",
        "columns": {"backup_price": "EUR/MWh"},
        "format": "Mean of the 5 minute market_backup_price inside each half hour.",
        "python": "src.imbalance_data.irl_imb_backup_price",
        "sources": ["imbalance_pricing"],
        "model_input": False,
    },
    {
        "name": "irl_get_previous_imb_prices",
        "role": "format",
        "grain": "30min",
        "columns": {
            "prev_PIMB_5min_0..5": "EUR/MWh",
            "prev_PMEA_0..5": "EUR/MWh",
            "prev_NIV": "MW",
            "prev_PIMB": "EUR/MWh",
        },
        "format": "For the settlement period starting at t, the six 5 minute prices and PMEAs "
                  "from [t - 30 min, t), plus the previous period's NIV and PIMB. "
                  "sort=True orders the six values ascending. Built from irl_imb_price and "
                  "irl_imb_settle_price.",
        "python": "src.imbalance_data.irl_get_previous_imb_prices",
        "sources": ["imbalance_pricing", "isem_niv_act_mwh", "isem_pimb_act_eur_mwh"],
        "model_input": False,
    },
    {
        "name": "irl_identify_high_ic_bids",
        "role": "format",
        "grain": "30min",
        "columns": {
            "n_5min_ic_above_strike": "count of 5 minute periods",
            "ic_above_strike": "flag",
        },
        "format": "Settlement periods where an interconnector action (I_NIMOYLE, I_ROIEWIC) "
                  "priced above the strike was in the ranked set. Built from irl_ranked_set "
                  "and irl_ro_strike_price.",
        "python": "src.imbalance_data.irl_identify_high_ic_bids",
        "sources": ["ranked_set"],
        "model_input": False,
    },
]


def by_name():
    names = [row["name"] for row in FUNCTIONS]
    if len(names) != len(set(names)):
        raise ValueError("duplicate function name in FUNCTIONS")
    return {row["name"]: row for row in FUNCTIONS}


def _columns(row):
    return ", ".join(f"{name} ({unit})" if unit else name for name, unit in row["columns"].items())


def report(model_only=False):
    by_name()
    rows = [row for row in FUNCTIONS if row["model_input"]] if model_only else FUNCTIONS
    if model_only and not rows:
        print("No function is marked model_input yet.")
        print("Set model_input=True on each feed the deployed model has to keep receiving.")
        return

    sources = {r["dataset"]: r for r in load_sources()}
    print(f"Data functions ({len(rows)})\n")
    unknown = []
    for row in rows:
        flag = "  [model input]" if row["model_input"] and not model_only else ""
        print(f"{row['name']}  ({row['role']}, {row['grain']}){flag}")
        print(f"  columns:  {_columns(row)}")
        print(f"  format:   {row['format']}")
        print(f"  python:   {row['python']}")
        for name in row["sources"]:
            src = sources.get(name)
            if src is None:
                unknown.append((row["name"], name))
                continue
            query = src["query"] or "query not kept"
            dims = f"dim {src['dim_id']}, " if src["dim_id"] else ""
            print(f"  source:   {name} ({dims}{src['database']}, {query})")
        print()

    if unknown:
        print("sources not in config/sources.csv:")
        for fn, name in unknown:
            print(f"  {fn}: {name}")


def main():
    parser = argparse.ArgumentParser(description="List the thesis data functions.")
    parser.add_argument("--model", action="store_true", help="only functions marked model_input")
    args = parser.parse_args()
    report(model_only=args.model)


if __name__ == "__main__":
    main()
