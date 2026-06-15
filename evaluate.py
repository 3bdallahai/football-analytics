import numpy as np
import pandas as pd
import yaml
import joblib

from ml.utils.db import get_engine
from ml.features.valuation_loader import ValuationDataLoader


# =========================
# CONFIG
# =========================
def load_cfg():
    with open("ml/config/valuation.yaml", "r") as f:
        return yaml.safe_load(f)


# =========================
# AGE FEATURE
# =========================
def add_age_features(df):
    if "age" in df.columns:
        df["age_curve"] = np.exp(-((df["age"] - 27) ** 2) / 50)
    return df


# =========================
# GROUP
# =========================
def get_group_series(df):
    pos = df["primary_position"].str.upper()
    return np.where(pos == "GK", "GK", pos)


# =========================
# LOAD MODELS
# =========================
def load_models(cfg):
    return {
        "GK": joblib.load(cfg["artifacts"]["gk_pipeline"]),
        "DF": joblib.load(cfg["artifacts"]["df_pipeline"]),
        "MF": joblib.load(cfg["artifacts"]["mf_pipeline"]),
        "FW": joblib.load(cfg["artifacts"]["fw_pipeline"]),
    }


# =========================
# KEEP LATEST SEASON ONLY
# =========================
def keep_latest_season(df):

    if "season_key" not in df.columns:
        print("⚠ No season_key found — fallback to latest row per player")
        return df.groupby("player_name").tail(1)

    df["season_key"] = df["season_key"].astype(str)

    latest_idx = df.groupby("player_name")["season_key"].idxmax()

    return df.loc[latest_idx].reset_index(drop=True)

# =========================
# MAIN
# =========================
def main():

    cfg = load_cfg()
    engine = get_engine()
    loader = ValuationDataLoader(engine)

    # =========================
    # LOAD DATA
    # =========================
    df = pd.concat(
        [loader.load_outfield(), loader.load_gk()],
        ignore_index=True
    )

    # =========================
    # KEEP ONLY LATEST SEASON
    # =========================
    df = keep_latest_season(df)

    # =========================
    # FEATURE ENGINEERING
    # =========================
    df = add_age_features(df)
    df["group"] = get_group_series(df)

    models = load_models(cfg)

    df["predicted_market_value"] = np.nan

    # =========================
    # PREDICTION (VECTORISED PER GROUP)
    # =========================
    for group, model in models.items():

        mask = df["group"] == group
        if mask.sum() == 0:
            continue

        feats = (
            cfg[f"{group.lower()}_numeric_features"]
            + cfg[f"{group.lower()}_categorical_features"]
        )

        X = df.loc[mask, feats]

        preds = model.predict(X)

        preds = np.expm1(preds)

        df.loc[mask, "predicted_market_value"] = preds

        print(f"{group}: predicted {len(preds)} players")

    # =========================
    # EVALUATION
    # =========================
    if "market_value_eur" in df.columns:

        eval_df = df.dropna(subset=["market_value_eur"])

        y_true = eval_df["market_value_eur"].values
        y_pred = eval_df["predicted_market_value"].values

        rmse = np.sqrt(np.mean((y_true - y_pred) ** 2))
        mae = np.mean(np.abs(y_true - y_pred))
        r2 = 1 - (np.sum((y_true - y_pred) ** 2) /
                  np.sum((y_true - np.mean(y_true)) ** 2))

        print("\n===== MODEL PERFORMANCE =====")
        print(f"RMSE: {rmse:,.2f}")
        print(f"MAE : {mae:,.2f}")
        print(f"R2  : {r2:.4f}")

    # =========================
    # DIFFERENCE FEATURES
    # =========================
    df["value_diff"] = df["predicted_market_value"] - df["market_value_eur"]
    df["abs_value_diff"] = df["value_diff"].abs()


    # =========================
    # SAVE OUTPUT
    # =========================
    output_path = "ml/output/valuation_predictions.csv"

    
    cols = [
        "player_key",
        "player_name",
        "primary_position",
        "club_name",
        "market_value_eur",
        "predicted_market_value",
        "value_diff",
        "abs_value_diff",
        "group"
    ]

    existing_cols = [c for c in cols if c in df.columns]

    df[existing_cols].to_csv(output_path, index=False)

    print(f"\nSaved predictions to: {output_path}")


if __name__ == "__main__":
    main()