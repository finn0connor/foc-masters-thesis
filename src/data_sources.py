"""Check config/sources.csv: every dataset, its dim_id and the query that pulls it.

    python -m src.data_sources                     # check registry, queries and thesis-data
    python -m src.data_sources --list              # print the registry (add --status use)
    python -m src.data_sources --root "C:\\...\\masters-thesis\\data"   # check another folder
    python -m src.data_sources --detail            # also list 'use' datasets not found

config/sources.csv has one row per dataset:

  dataset          file / master name; {dp} is filled from decision_points
  folder           where the file goes under thesis-data/individual_csvs; may use {dp}
  dim_id           Vor F_D_ID; several as 9408;18385, a range as 9685-9702; blank for bm_public
  database         vor or bm_public
  query            name in database/queries/__init__.py; blank if the query was not kept
  params           extra query arguments, e.g. resource_name=GU_400360 (; between several)
  decision_points  da;ida1;ida2;ida3 for forecasts
  status           use (in the master), not_used, rejected (checked and unusable)
  pulled_by        script in database/archive/ that ran the pull, or "not kept"
  note

The checks:
  - every query named exists in database/queries (only where database/ exists)
  - every dim_id is in database/dim_cheat_sheet.csv
  - every raw CSV is in the registry: matched on the dim_id stored in the file,
    or on its name if it has none, and the registry name agrees with the file name
  - every dataset with status use was found
"""

import argparse
import csv
import importlib
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "config" / "sources.csv"
DATABASE_DIR = ROOT / "database"
CHEAT_SHEET = DATABASE_DIR / "dim_cheat_sheet.csv"
STATUSES = ("use", "not_used", "rejected")

DATE_SUFFIX = re.compile(r"[_\- ](\d{4}-\d{2}-\d{2}|\d{4}_\d{2})$")   # newer extract, or a monthly file


def snake(name):
    return re.sub(r"[^0-9a-zA-Z]+", "_", str(name)).strip("_").lower()


def parse_dims(text):
    dims = []
    for part in filter(None, (p.strip() for p in str(text).split(";"))):
        if "-" in part:
            lo, hi = part.split("-")
            dims.extend(range(int(lo), int(hi) + 1))
        else:
            dims.append(int(part))
    return dims


# ============================================================================
# Registry
# ============================================================================
def load_sources(expand=True):
    """Registry rows. With expand, a {dp} dataset becomes one row per decision point."""
    with open(SOURCES, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    bad = [r["dataset"] for r in rows if r["status"] not in STATUSES]
    if bad:
        raise ValueError(f"status must be one of {STATUSES}: {bad}")
    if not expand:
        return rows
    out = []
    for r in rows:
        dps = [d for d in r["decision_points"].split(";") if d]
        if "{dp}" in r["dataset"]:
            out.extend({**r, "dataset": r["dataset"].format(dp=dp), "folder": r["folder"].format(dp=dp),
                        "decision_point": dp} for dp in dps)
        else:
            out.append({**r, "decision_point": ""})
    return out


def load_cheat_sheet():
    if not CHEAT_SHEET.exists():
        return None
    with open(CHEAT_SHEET, newline="", encoding="utf-8-sig") as f:
        return {int(r["dim_id"]): r for r in csv.DictReader(f) if r["dim_id"].strip().isdigit()}


def load_queries():
    """Query names in database/queries, or None if database/ is not on this machine."""
    if not (DATABASE_DIR / "queries" / "__init__.py").exists():
        return None
    return set(importlib.import_module("database.queries").QUERIES)


# ============================================================================
# Raw data
# ============================================================================
def default_roots():
    try:
        from config.paths import RAW_DIR
    except FileNotFoundError as err:
        print(f"thesis-data not found, skipping the data check: {err}")
        return []
    return [RAW_DIR]


def scan(root):
    """One record per dataset found under root: name, dim_id from the first row, files."""
    found = {}
    for path in sorted(Path(root).rglob("*.csv")):
        if path.name.startswith("_"):
            continue
        name = snake(DATE_SUFFIX.sub("", path.stem))
        try:
            with open(path, newline="", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                header = next(reader, [])
                first = next(reader, [])
        except (OSError, UnicodeDecodeError):
            continue
        dim = dict(zip(header, first)).get("dim_id", "").strip()
        rec = found.setdefault(name, {"name": name, "dim_id": int(float(dim)) if dim else None, "files": []})
        rec["files"].append(path.relative_to(root).as_posix())
    return list(found.values())


def check_data(rows, root, detail=False):
    by_dim = defaultdict(list)
    for r in rows:
        for d in parse_dims(r["dim_id"]):
            by_dim[d].append(r)
    by_name = {r["dataset"]: r for r in rows}

    unregistered, renamed, matched = [], [], set()
    for rec in scan(root):
        if rec["dim_id"] is not None and rec["dim_id"] in by_dim:
            candidates = by_dim[rec["dim_id"]]
            tokens = set(rec["name"].split("_"))
            same_dp = [r for r in candidates if r["decision_point"] in tokens]
            candidates = same_dp or candidates
            hit = next((r for r in candidates if r["dataset"] == rec["name"]), None)
            if hit is None:
                hit = candidates[0]
                renamed.append((rec, [r["dataset"] for r in candidates]))
            matched.update(r["dataset"] for r in candidates if r["dataset"] == rec["name"] or hit is r)
        elif rec["name"] in by_name:
            matched.add(rec["name"])
        else:
            unregistered.append(rec)

    missing = [r["dataset"] for r in rows if r["status"] == "use" and r["dataset"] not in matched]
    print(f"\nthesis-data: {root}")
    print(f"  {len(matched)} registry datasets found")
    if unregistered:
        print(f"  {len(unregistered)} datasets not in config/sources.csv (add a row):")
        for rec in unregistered:
            dim = rec["dim_id"] if rec["dim_id"] is not None else "-"
            print(f"    {rec['name']:<52} dim {dim:<6} {rec['files'][0]}")
    if renamed:
        print(f"  {len(renamed)} files whose name differs from the registry (same dim_id):")
        for rec, names in renamed:
            print(f"    {rec['name']:<52} dim {rec['dim_id']:<6} registry: {', '.join(names)}")
    if missing:
        print(f"  {len(missing)} 'use' datasets not in this folder"
              + (":" if detail else " (--detail to list them)"))
        if detail:
            for name in missing:
                print(f"    {name}")
    return not (unregistered or renamed)


# ============================================================================
# Report
# ============================================================================
def check_registry(rows, queries, cheat):
    ok = True
    print(f"config/sources.csv: {len(rows)} datasets, counting each decision point separately: "
          + ", ".join(f"{n} {s}" for s, n in Counter(r["status"] for r in rows).items()))

    no_query = sorted(r["dataset"] for r in rows if r["status"] == "use" and not r["query"])
    if no_query:
        print(f"  {len(no_query)} 'use' datasets with no query kept (a live pull cannot rebuild them yet):")
        for name in no_query:
            print(f"    {name}")

    if queries is None:
        print("  database/queries not on this machine, query names not checked")
    else:
        unknown = sorted({r["query"] for r in rows if r["query"] and r["query"] not in queries})
        if unknown:
            ok = False
            print(f"  queries not in database/queries/__init__.py: {', '.join(unknown)}")

    if cheat is None:
        print("  database/dim_cheat_sheet.csv not on this machine, dim_ids not checked")
    else:
        dims = {d for r in rows for d in parse_dims(r["dim_id"])}
        absent = sorted(d for d in dims if d not in cheat)
        if absent:
            print(f"  {len(absent)} dim_ids not in the cheat sheet: {', '.join(map(str, absent))}")
    return ok


def print_list(rows, cheat, status=None):
    rows = [r for r in rows if status is None or r["status"] == status]
    for r in rows:
        dims = r["dim_id"] or "-"
        info = ""
        if cheat and r["dim_id"]:
            first = cheat.get(parse_dims(r["dim_id"])[0])
            if first:
                info = f"  [{first['dim_name']} | {first['time_interval']} | {first['source_name']}]"
        query = r["query"] or "(query not kept)"
        if r["params"]:
            query += f"({r['params']})"
        dps = f" @ {r['decision_points']}" if r["decision_points"] else ""
        print(f"{r['status']:<9} {r['dataset']:<48} {dims:<11} {query}{dps}{info}")
        if r["note"]:
            print(f"{'':<10}{r['note']}")


def main():
    parser = argparse.ArgumentParser(description="Check the data source registry.")
    parser.add_argument("--list", action="store_true", help="print the registry")
    parser.add_argument("--status", choices=STATUSES, help="with --list, only this status")
    parser.add_argument("--root", action="append", help="folder of raw CSVs to check (default: thesis-data)")
    parser.add_argument("--detail", action="store_true", help="list 'use' datasets missing from the folder")
    args = parser.parse_args()

    cheat = load_cheat_sheet()
    if args.list:
        print_list(load_sources(expand=False), cheat, args.status)
        return

    rows = load_sources()
    ok = check_registry(rows, load_queries(), cheat)
    for root in args.root or default_roots():
        ok = check_data(rows, Path(root), args.detail) and ok
    print("\nall checks passed" if ok else "\nsome checks need attention")


if __name__ == "__main__":
    main()
