"""
load_valuation_predictions.py
-----------------------------
Runs market value prediction pipeline and writes results to Snowflake staging.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
from datetime import datetime, timezone
import time
import uuid

import numpy as np
import pandas as pd
import yaml
import joblib

from ml.utils.db import get_engine
from ml.features.valuation_loader import ValuationDataLoader
from ml.loaders.snowflake_writer import write_to_staging


# ---------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------

def load_cfg():
    with open("ml/config/valuation.yaml", "r") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------
# Feature engineering
# ---------------------------------------------------------------------

def add_age_features(df: pd.DataFrame) -> pd.DataFrame:
    if "age" in df.columns:
        df["age_curve"] = np.exp(-((df["age"] - 27) ** 2) / 50)
    return df


def get_group_series(df: pd.DataFrame) -> pd.Series:
    pos = df["primary_position"].str.upper()
    return np.where(pos == "GK", "GK", pos)


def keep_latest_season(df: pd.DataFrame) -> pd.DataFrame:
    if "season_key" not in df.columns:
        return df.groupby("player_name").tail(1)

    df["season_key"] = df["season_key"].astype(str)
    latest_idx = df.groupby("player_name")["season_key"].idxmax()
    return df.loc[latest_idx].reset_index(drop=True)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def make_prediction_id(player_key: int, season_key: str, model_version: str) -> str:
    raw = f"{player_key}|{season_key}|{model_version}"
    return hashlib.sha256(raw.encode()).hexdigest()


def load_models(cfg: dict):
    return {
        "GK": joblib.load(cfg["artifacts"]["gk_pipeline"]),
        "DF": joblib.load(cfg["artifacts"]["df_pipeline"]),
        "MF": joblib.load(cfg["artifacts"]["mf_pipeline"]),
        "FW": joblib.load(cfg["artifacts"]["fw_pipeline"]),
    }


# ---------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------

def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    rmse = float(np.sqrt(np.mean((y_true - y_pred) ** 2)))
    mae = float(np.mean(np.abs(y_true - y_pred)))
    r2 = float(1 - np.sum((y_true - y_pred) ** 2) /
               np.sum((y_true - np.mean(y_true)) ** 2))
    return {"rmse": rmse, "mae": mae, "r2": r2}


# ---------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------

def run_valuation_pipeline(model_version: str):

    t0 = time.perf_counter()

    cfg = load_cfg()
    engine = get_engine()
    loader = ValuationDataLoader(engine)

    # -----------------------------
    # Load data
    # -----------------------------
    df = pd.concat(
        [loader.load_outfield(), loader.load_gk()],
        ignore_index=True
    )

    df = keep_latest_season(df)
    df = add_age_features(df)

    df["group"] = get_group_series(df)

    models = load_models(cfg)
    df["predicted_market_value"] = np.nan

    # -----------------------------
    # Feature check helper
    # -----------------------------
    def check_features(feats, data):
        missing = [f for f in feats if f not in data.columns]
        if missing:
            raise ValueError(f"Missing features: {missing}")

    # -----------------------------
    # Prediction
    # -----------------------------
    for group, model in models.items():

        mask = df["group"] == group
        if mask.sum() == 0:
            continue

        feats = (
            cfg[f"{group.lower()}_numeric_features"]
            + cfg[f"{group.lower()}_categorical_features"]
        )

        check_features(feats, df)

        X = df.loc[mask, feats]

        preds = np.expm1(model.predict(X))
        df.loc[mask, "predicted_market_value"] = preds

        logger.info("%s: predicted %d players", group, mask.sum())

    # -----------------------------
    # Metrics
    # -----------------------------
    eval_df = df[
        df["market_value_eur"].notna() &
        df["predicted_market_value"].notna()
    ]

    metrics = {}

    if not eval_df.empty:
        metrics = compute_metrics(
            eval_df["market_value_eur"].values,
            eval_df["predicted_market_value"].values
        )

        logger.info(
            "RMSE=%.2f  MAE=%.2f  R2=%.4f",
            metrics["rmse"],
            metrics["mae"],
            metrics["r2"],
        )

    # -----------------------------
    # Timing
    # -----------------------------
    duration = time.perf_counter() - t0
    timestamp = datetime.now(timezone.utc)

    # -----------------------------
    # Build prediction rows
    # -----------------------------
    rows = []

    for _, row in df.iterrows():

        if pd.isna(row.get("player_key")):
            continue

        if pd.isna(row.get("predicted_market_value")):
            continue

        player_key = int(row["player_key"])
        season_key = str(row.get("season_key", "unknown"))

        rows.append({
            "prediction_id": make_prediction_id(
                player_key,
                season_key,
                model_version
            ),
            "player_key": player_key,
            "season_key": season_key,
            "actual_market_value": row.get("market_value_eur"),
            "predicted_market_value": float(row["predicted_market_value"]),
            "age": row.get("age"),
            "primary_position": row.get("group"),
            "model_version": model_version,
            "prediction_timestamp": timestamp,
        })

    pred_df = pd.DataFrame(rows)

    # -----------------------------
    # Write predictions
    # -----------------------------
    write_to_staging(
        pred_df,
        "STG_MARKET_VALUE_PREDICTIONS",
        overwrite=False
    )

    # -----------------------------
    # Model run log
    # -----------------------------
    run_df = pd.DataFrame([{
        "run_id": str(uuid.uuid4()),
        "model_name": "valuation_pipeline",
        "run_timestamp": timestamp,
        "training_rows": len(df),
        "rmse": metrics.get("rmse"),
        "mae": metrics.get("mae"),
        "r2": metrics.get("r2"),
        "best_model": False,
        "duration_seconds": duration,
        "model_version": model_version,
    }])

    write_to_staging(
        run_df,
        "STG_MODEL_RUNS",
        overwrite=False
    )

    logger.info(
        "Done in %.1fs | %d predictions written",
        duration,
        len(pred_df)
    )


# ---------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------

def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--model-version", required=True)

    args = parser.parse_args()

    run_valuation_pipeline(args.model_version)


if __name__ == "__main__":
    main()