import getpass
import os
from pathlib import Path

# Where I run this repo from:
# 1) Personal laptop (user finno), repo: C:\Users\finno\MAI Project - Github\foc-masters-thesis
# 2) Trinity lab PCs (user FOCONNO1), repo: C:\Users\FOCONNO1\...\foc-masters-thesis
# 3) ElectroRoute laptop (user oconnorf), repo: C:\Users\oconnorf\College Work\foc-masters-thesis
#
# 1 and 2 share the TCD OneDrive and the repo's own .venv.
# 3 uses the ElectroRoute environment; its database pull scripts live in database/ (gitignored).
# The dim_id and query behind each dataset are tracked in config/sources.csv.

TCD_DATA = Path("OneDrive - Trinity College Dublin") / "5th Year" / "MAI Project" / "thesis-data"
ER_DATA = Path("OneDrive - Electroroute Ireland") / "thesis-data"

# thesis-data location for each machine, found from the Windows username
MACHINES = {
    "finno": ("personal laptop", Path.home() / TCD_DATA),
    "foconno1": ("Trinity lab PC", Path.home() / TCD_DATA),
    "oconnorf": ("ElectroRoute laptop", Path.home() / ER_DATA),
}


def find_data_dir():
    # 1. THESIS_DATA, if set, always wins - and a bad path is an error, not a fallback
    env_path = os.environ.get("THESIS_DATA")
    if env_path:
        if not Path(env_path).exists():
            raise FileNotFoundError(
                f"THESIS_DATA is set to {env_path}, but that folder does not exist. "
                "Fix the path (re-run setup.bat or setx THESIS_DATA ...) or unset it."
            )
        return Path(env_path), "THESIS_DATA"

    # 2. the known location for this machine
    user = getpass.getuser().lower()
    if user in MACHINES:
        machine, path = MACHINES[user]
        if path.exists():
            return path, machine
        raise FileNotFoundError(
            f"On the {machine} ({user}), but thesis-data is not at {path}. "
            "Check OneDrive has synced, or set THESIS_DATA."
        )

    # 3. anyone else: try every known layout
    for path in [Path.home() / TCD_DATA, Path.home() / ER_DATA]:
        if path.exists():
            return path, "found under home folder"
    raise FileNotFoundError(
        f"thesis-data folder not found for user {user}. Set the THESIS_DATA environment "
        "variable to the folder's full path (setup.bat does this), or add this machine to "
        "MACHINES in config/paths.py."
    )


DATA_DIR, MACHINE = find_data_dir()
RAW_DIR = DATA_DIR / "individual_csvs"
RAW_30MIN_DIR = RAW_DIR / "30_min"   # one subfolder per category, e.g. imbalance\ - builds the master dataset
RAW_5MIN_DIR = RAW_DIR / "5_min"     # 5 minute imbalance pricing and ranked sets
PROCESSED_DIR = DATA_DIR / "processed"