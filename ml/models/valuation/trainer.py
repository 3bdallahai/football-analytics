import yaml
import numpy as np

from ml.utils.db import get_engine
from ml.features.valuation_loader import ValuationDataLoader
from ml.models.valuation.model import ValuationModel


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
# POSITION GROUP
# =========================
def get_group(pos):
    pos = str(pos).upper()
    if pos == "DF":
        return "DF"
    elif pos == "MF":
        return "MF"
    elif pos == "FW":
        return "FW"
    elif pos in ["GK", "GOALKEEPER"]:
        return "GK"
    return None


# =========================
# MAIN
# =========================
def main():

    engine = get_engine()
    loader = ValuationDataLoader(engine)
    cfg = load_cfg()

    df = loader.load_outfield()
    df_gk = loader.load_gk()

    df = df.copy()
    df = df._append(df_gk, ignore_index=True)

    
    df = add_age_features(df)
    df["position_group"] = df["primary_position"].apply(get_group)

    # =========================
    # GK MODEL
    # =========================
    gk_df = df[df["position_group"] == "GK"]

    print("Training GK:", len(gk_df))

    ValuationModel.train(
        df=gk_df,
        num_feats=cfg["gk_numeric_features"],
        cat_feats=cfg["gk_categorical_features"],
        cfg=cfg,
        save_path=cfg["artifacts"]["gk_pipeline"]
    )

    # =========================
    # DF / MF / FW MODELS
    # =========================
    for group in ["DF", "MF", "FW"]:

        group_df = df[df["position_group"] == group]

        print(f"Training {group}: {len(group_df)}")

        ValuationModel.train(
            df=group_df,
            num_feats=cfg[f"{group.lower()}_numeric_features"],
            cat_feats=cfg[f"{group.lower()}_categorical_features"],
            cfg=cfg,
            save_path=cfg["artifacts"][f"{group.lower()}_pipeline"]
        )

    print("Training completed")


if __name__ == "__main__":
    main()