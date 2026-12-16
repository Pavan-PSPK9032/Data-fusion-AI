"""Business forecasting with model evaluation, holdout metrics and confidence intervals."""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from app.analytics.common import find_columns, label_of, load_frame, pick_best, rnd, to_jsonable
from app.core.config import settings


def _fourier(month: int) -> list[float]:
    angle = 2 * math.pi * (month - 1) / 12
    return [math.sin(angle), math.cos(angle), math.sin(2 * angle), math.cos(2 * angle)]


def _linear_features(t_values: np.ndarray, months: list[int]) -> np.ndarray:
    rows = []
    for t, month in zip(t_values, months):
        rows.append([float(t), *_fourier(int(month))])
    return np.asarray(rows, dtype=float)


def _fit_predict_linear(train_values: np.ndarray, train_months: list[int], future_months: list[int]) -> np.ndarray | None:
    n = len(train_values)
    if n < 4:
        return None
    X = _linear_features(np.arange(n), train_months)
    X = np.column_stack([np.ones(len(X)), X])
    y = train_values.astype(float)
    try:
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    except np.linalg.LinAlgError:
        return None
    future_t = np.arange(n, n + len(future_months))
    Xf = _linear_features(future_t, future_months)
    Xf = np.column_stack([np.ones(len(Xf)), Xf])
    return Xf @ coef


def _rf_features(t: int, month: int, lags: list[float]) -> list[float]:
    return [float(t), *_fourier(month), *lags]


def _fit_predict_forest(train_values: np.ndarray, train_months: list[int], future_months: list[int]) -> np.ndarray | None:
    try:
        from sklearn.ensemble import RandomForestRegressor
    except ImportError:
        return None
    lag_count = 3
    n = len(train_values)
    if n < lag_count + 4:
        return None
    rows, targets = [], []
    for i in range(lag_count, n):
        lags = [float(train_values[i - 1 - j]) for j in range(lag_count)]
        rows.append(_rf_features(i, train_months[i], lags))
        targets.append(float(train_values[i]))
    if len(rows) < 3:
        return None
    model = RandomForestRegressor(n_estimators=150, max_depth=8, min_samples_leaf=1, random_state=42)
    try:
        model.fit(np.asarray(rows, dtype=float), np.asarray(targets, dtype=float))
    except Exception:
        return None
    history = [float(v) for v in train_values]
    preds: list[float] = []
    for k, month in enumerate(future_months):
        t = n + k
        lags = [history[-1 - j] for j in range(lag_count)]
        pred = float(model.predict(np.asarray([_rf_features(t, month, lags)], dtype=float))[0])
        preds.append(pred)
        history.append(pred)
    return np.asarray(preds, dtype=float)


def _metrics(actual: np.ndarray, predicted: np.ndarray) -> dict[str, Any]:
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    errors = actual - predicted
    mae = float(np.mean(np.abs(errors)))
    rmse = float(np.sqrt(np.mean(errors**2)))
    non_zero = np.abs(actual) > 1e-9
    mape = float(np.mean(np.abs(errors[non_zero] / actual[non_zero])) * 100) if non_zero.any() else None
    ss_res = float(np.sum(errors**2))
    ss_tot = float(np.sum((actual - actual.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else None
    return {"mae": rnd(mae), "rmse": rnd(rmse), "mape": rnd(mape), "r2": rnd(r2, 3), "holdout_points": int(len(actual))}


MODEL_LABELS = {
    "linear": "Linear regression (trend + annual seasonality)",
    "random_forest": "Random Forest (lags + seasonality, recursive)",
}


def forecast_frame(
    df: pd.DataFrame,
    schema: list[dict[str, Any]],
    *,
    measure: str | None = None,
    horizon: int = 6,
    model: str = "auto",
) -> dict[str, Any]:
    """Forecast a monthly measure from a cleaned DataFrame. Returns available=False with a reason if not suitable."""
    horizon = int(horizon)
    if horizon < 1 or horizon > settings.max_forecast_horizon:
        return to_jsonable({"available": False, "reason": f"The forecast horizon must be between 1 and {settings.max_forecast_horizon} months."})

    def unavailable(reason: str, **extra: Any) -> dict[str, Any]:
        return to_jsonable({"available": False, "reason": reason, **extra})

    date_candidates = [p for p in find_columns(schema, {"date"}, roles=("date",), dtypes=("datetime",), only_unambiguous=False) if p["name"] in df.columns]
    date_p = pick_best(date_candidates, ("order", "purchase", "invoice", "transaction", "sale", "created"))
    if date_p is None:
        return unavailable("Forecasting needs a recognized date column with at least 8 monthly periods. No date column was found.")
    date_col = date_p["name"]
    dates = pd.to_datetime(df[date_col], errors="coerce")
    if dates.notna().sum() < settings.min_forecast_periods:
        return unavailable(f"Forecasting needs at least {settings.min_forecast_periods} rows with valid dates in '{date_col}'.")

    # ---- measure selection ----
    numeric = [p for p in schema if p.get("dtype") in ("integer", "float") and p.get("role") != "identifier" and p.get("semantic") not in ("date_part", "percent") and p["name"] in df.columns]
    chosen: dict[str, Any] | None = None
    if measure:
        chosen = next((p for p in numeric if p["name"] == measure), None)
        if chosen is None:
            return unavailable(f"Column '{measure}' is not a numeric measure available for forecasting.")
        if chosen.get("ambiguous") and not chosen.get("confirmed"):
            return unavailable(f"Column '{measure}' has an ambiguous business meaning. Confirm its role in Data Explorer before forecasting.")
    else:
        for semantics in ({"revenue"}, {"profit"}, {"cost"}, {"quantity"}, {"price"}):
            chosen = pick_best([p for p in numeric if p.get("semantic") in semantics and not p.get("ambiguous")], ("total", "amount"))
            if chosen is not None:
                break
        if chosen is None:
            candidates = [p for p in numeric if not p.get("ambiguous")]
            chosen = candidates[0] if candidates else None
    if chosen is None:
        return unavailable("No suitable numeric measure was found. Confirm an ambiguous amount column in Data Explorer or upload data with a numeric measure.")
    col = chosen["name"]
    is_money = chosen.get("semantic") in ("revenue", "cost", "profit", "price")
    currency = chosen.get("currency") if is_money else None
    measure_meta = {"column": col, "label": label_of(chosen), "semantic": chosen.get("semantic"), "currency": currency, "format": "currency" if is_money else "number"}

    # ---- monthly aggregation ----
    working = pd.DataFrame({"date": dates, "value": pd.to_numeric(df[col], errors="coerce")}).dropna()
    if working.empty:
        return unavailable(f"Column '{col}' has no numeric values that can be aggregated by month.")
    working["period"] = working["date"].dt.to_period("M").dt.to_timestamp()
    monthly = working.groupby("period")["value"].sum().sort_index()
    if len(monthly) < settings.min_forecast_periods:
        return unavailable(f"Forecasting needs at least {settings.min_forecast_periods} monthly periods with data. Found {len(monthly)}. Upload a longer history to enable forecasts.")
    full_index = pd.date_range(monthly.index.min(), monthly.index.max(), freq="MS")
    missing_months = [d for d in full_index if d not in monthly.index]
    monthly = monthly.reindex(full_index, fill_value=0.0)
    values = monthly.to_numpy(dtype=float)
    months = [int(d.month) for d in monthly.index]
    n = len(values)
    if float(np.abs(values).sum()) < 1e-9:
        return unavailable(f"Column '{col}' is zero in every month; there is no trend to forecast.")

    # ---- holdout evaluation ----
    n_test = max(2, min(6, int(round(n * 0.25))))
    if n_test >= n - 3:
        n_test = max(1, n - 4)
    train_values = values[:-n_test]
    train_months = months[:-n_test]
    test_months = months[-n_test:]
    actual = values[-n_test:]

    model_keys = ["linear", "random_forest"] if model == "auto" else [model]
    evaluations: list[dict[str, Any]] = []
    best_key: str | None = None
    best_rmse = float("inf")
    for key in model_keys:
        predict_fn = _fit_predict_linear if key == "linear" else _fit_predict_forest
        try:
            preds = predict_fn(train_values, train_months, test_months)
        except Exception:
            preds = None
        if preds is None or len(preds) != len(actual):
            continue
        metrics = _metrics(actual, preds)
        evaluations.append({"key": key, "label": MODEL_LABELS[key], **metrics})
        if metrics["rmse"] is not None and float(metrics["rmse"]) < best_rmse:
            best_rmse = float(metrics["rmse"])
            best_key = key
    if best_key is None:
        # Fall back to linear even if holdout evaluation was not possible.
        best_key = "linear" if model == "auto" else model
        best_metrics = _metrics(actual, _fit_predict_linear(train_values, train_months, test_months) or np.zeros_like(actual))
    else:
        best_metrics = next(e for e in evaluations if e["key"] == best_key)

    # ---- final fit on all history ----
    future_dates = pd.date_range(monthly.index.max() + pd.offsets.MonthBegin(1), periods=horizon, freq="MS")
    future_months = [int(d.month) for d in future_dates]
    predict_fn = _fit_predict_linear if best_key == "linear" else _fit_predict_forest
    try:
        future_values = predict_fn(values, months, future_months)
    except Exception:
        future_values = None
    if future_values is None and best_key != "linear":
        best_key = "linear"
        best_metrics = next((e for e in evaluations if e["key"] == "linear"), {**best_metrics})
        future_values = _fit_predict_linear(values, months, future_months)
    if future_values is None:
        return unavailable("The forecasting model could not be fitted to this series. It may have too few periods or no variation.")

    # Residual-based interval that widens slowly with the horizon.
    rmse_value = float(best_metrics.get("rmse") or 0.0)
    if rmse_value <= 0:
        # Estimate from in-sample error when holdout error is zero.
        fitted = predict_fn(values[:-1], months[:-1], [months[-1]]) if len(values) > 4 else None
        rmse_value = float(abs(values[-1] - fitted[0])) if fitted is not None and len(fitted) else 0.0
    non_negative = is_money or chosen.get("semantic") == "quantity"

    history = [{"period": d.strftime("%Y-%m"), "date": d.isoformat(), "value": rnd(v), "type": "actual"} for d, v in zip(monthly.index, values)]
    forecast_points: list[dict[str, Any]] = []
    for step, (d, v) in enumerate(zip(future_dates, future_values), start=1):
        margin = 1.96 * rmse_value * math.sqrt(1 + step / max(1, n))
        lower = float(v) - margin
        if non_negative:
            lower = max(0.0, lower)
        forecast_points.append(
            {
                "period": d.strftime("%Y-%m"),
                "date": d.isoformat(),
                "value": rnd(v),
                "lower": rnd(lower),
                "upper": rnd(float(v) + margin),
                "type": "forecast",
                "step": step,
            }
        )
    if not history or not forecast_points:
        return unavailable("The forecast did not produce any future periods.")
    # A continuous line for the chart: last actual point is repeated as the first forecast anchor.
    combined = history + forecast_points
    series = []
    for idx, point in enumerate(combined):
        is_forecast = point["type"] == "forecast"
        series.append(
            {
                "period": point["period"],
                "value": rnd(point["value"]),
                "actual": rnd(point["value"]) if not is_forecast else None,
                "forecast": rnd(point["value"]) if is_forecast else None,
                "lower": rnd(point.get("lower")) if is_forecast else None,
                "upper": rnd(point.get("upper")) if is_forecast else None,
                "type": point["type"],
            }
        )
    # Bridge the gap between the final actual point and the forecast line.
    if history and forecast_points:
        series[len(history) - 1]["forecast"] = history[-1]["value"]

    notes: list[str] = []
    if missing_months:
        notes.append(f"{len(missing_months)} calendar month(s) without records were filled with zero before modelling: {', '.join(d.strftime('%Y-%m') for d in missing_months[:12])}.")
    limits = [
        "Forecasts assume that past patterns (trend and seasonality) continue. Promotions, price changes, supply shocks and new competitors are not known to the model.",
        "Confidence intervals come from holdout RMSE and widen with the forecast horizon. They are approximate, not guaranteed bounds.",
        "Monthly totals are summed from the selected measure without currency conversion; check the currency shown above.",
        "Model selection uses a holdout of the most recent months. With a short history, accuracy metrics are unstable.",
    ]
    if best_key == "random_forest":
        limits.append("Random Forest forecasts are recursive: each predicted month becomes an input for the next month, so errors can accumulate over long horizons.")

    return to_jsonable(
        {
            "available": True,
            "measure": measure_meta,
            "measure_options": [{"column": p["name"], "label": label_of(p), "format": "currency" if p.get("semantic") in ("revenue", "cost", "profit", "price") else "number"} for p in numeric if not p.get("ambiguous")],
            "date_column": date_col,
            "aggregation": "monthly sum",
            "periods_used": n,
            "history_periods": len(history),
            "horizon": horizon,
            "history": history,
            "forecast": forecast_points,
            "series": series,
            "metrics": best_metrics,
            "models_evaluated": evaluations,
            "selected_model": {"key": best_key, "label": MODEL_LABELS.get(best_key, best_key), "reason": "Lowest holdout RMSE among evaluated models." if model == "auto" and len(evaluations) > 1 else ("Selected model evaluated on holdout." if evaluations else "Linear fallback used because holdout evaluation was not possible.")},
            "test_period": {"start": full_index[-n_test].strftime("%Y-%m"), "end": full_index[-1].strftime("%Y-%m"), "points": n_test},
            "notes": notes,
            "limitations": limits,
        }
    )


def forecast_dataset(dataset, *, measure: str | None = None, horizon: int = 6, model: str = "auto") -> dict[str, Any]:
    df, load_meta = load_frame(dataset)
    schema = load_meta["columns"]
    result = forecast_frame(df, schema, measure=measure, horizon=horizon, model=model)
    if load_meta["sampled"] and result.get("available"):
        result.setdefault("notes", []).append(f"Analysis used the first {load_meta['rows_analysed']} of {load_meta['total_rows']} rows (MAX_ANALYSIS_ROWS).")
    return result
