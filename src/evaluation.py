"""Error metrics for PIMB forecasts, overall and on spike periods."""

import numpy as np
import pandas as pd

SPIKE_FLAGS = {"up_99": "upper p99", "up_95": "upper p95", "down_05": "lower p05", "down_01": "lower p01"}


def _errors(actual, forecast):
    ok = actual.notna() & forecast.notna()
    return (forecast - actual)[ok]


def metrics(actual, forecast, labels=None):
    """MAE, RMSE and bias (forecast - actual) in EUR/MWh, then MAE on each spike class."""
    e = _errors(actual, forecast)
    out = {"periods": len(e), "MAE": e.abs().mean(), "RMSE": np.sqrt((e ** 2).mean()), "bias": e.mean()}
    if labels is not None:
        for flag, name in SPIKE_FLAGS.items():
            spikes = labels[flag].reindex(e.index).fillna(False).astype(bool)
            out[f"MAE {name}"] = e[spikes].abs().mean()
            out[f"bias {name}"] = e[spikes].mean()
    return out


def summary(actual, forecasts, labels=None, reference=None):
    """One row per forecast. rMAE = MAE / MAE of `reference` (< 1 beats it)."""
    table = pd.DataFrame({name: metrics(actual, f, labels) for name, f in forecasts.items()}).T
    if reference is not None:
        table.insert(1, "rMAE", table["MAE"] / table.loc[reference, "MAE"])
    return table


def by_group(actual, forecasts, groups):
    """MAE of each forecast within each group (e.g. year, hour of day)."""
    return pd.DataFrame({name: (f - actual).abs().groupby(groups).mean()
                         for name, f in forecasts.items()})
