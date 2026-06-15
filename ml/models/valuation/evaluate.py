from __future__ import annotations

import pandas as pd
import numpy as np
import joblib
import yaml

from ml.features.valuation_loader import ValuationDataLoader
from ml.utils.db import get_engine


# =========================
# LOAD CONFIG
# =========================
CFG_PATH = "ml/config/valuation.yaml"


def load_cfg():
    with open(CFG_PATH, "r") as f:
        return yaml.safe_load(f)


# =========================
# LOAD MODELS
# =========================
def load_models(cfg):
    outfield_model = joblib.load(cfg["artifacts"]["outfield_pipeline"])
    gk_model = joblib.load(cfg["artifacts"]["gk_pipeline"])
    return outfield_model, gk_model


# =========================
# ROUTER
# =========================
def is_gk(row):
    return str(row["primary_position"]).upper() in ["GK", "GOALKEEPER"]


def predict_row(row, outfield_model, gk_model, cfg):
    model = gk_model if is_gk(row) else outfield_model

    feats = cfg["gk_numeric_features"] + cfg["gk_categorical_features"] \
        if is_gk(row) else cfg["outfield_numeric_features"] + cfg["outfield_categorical_features"]

    return model.predict(row[feats].to_frame().T)[0]


# =========================
# MAIN EVALUATION
# =========================
def main():

    cfg = load_cfg()

    engine = get_engine()
    loader = ValuationDataLoader(engine)

    # Load both marts
    df_out = loader.load_outfield()
    df_gk = loader.load_gk()

    df = pd.concat([df_out, df_gk], ignore_index=True)

    outfield_model, gk_model = load_models(cfg)

    preds = []
    for _, row in df.iterrows():
        preds.append(predict_row(row, outfield_model, gk_model, cfg))

    df["predicted_market_value"] = preds

    # =========================
    # EVALUATION (if target exists)
    # =========================
    if "market_value_eur" in df.columns:

        df_eval = df.dropna(subset=["market_value_eur"])

        y_true = df_eval["market_value_eur"]
        y_pred = df_eval["predicted_market_value"]

        rmse = np.sqrt(np.mean((y_true - y_pred) ** 2))
        mae = np.mean(np.abs(y_true - y_pred))
        r2 = 1 - (np.sum((y_true - y_pred) ** 2) /
                  np.sum((y_true - np.mean(y_true)) ** 2))

        print("\n===== MODEL PERFORMANCE =====")
        print(f"RMSE: {rmse:,.2f}")
        print(f"MAE : {mae:,.2f}")
        print(f"R2  : {r2:.4f}")

    # =========================
    # SAMPLE OUTPUT
    # =========================
    print("\n===== SAMPLE PREDICTIONS =====")
    print(
        df[[
            "player_name",
            "primary_position",
            "club_name",
            "market_value_eur",
            "predicted_market_value"
        ]].head(10)
    )


if __name__ == "__main__":
    main()