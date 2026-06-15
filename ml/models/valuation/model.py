import numpy as np
import pandas as pd
import joblib
import yaml
import os

from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.impute import SimpleImputer

from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor

from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


class ValuationModel:

    def __init__(self, pipeline, feature_cols, cfg, log_transform=True):
        self.pipeline = pipeline
        self.feature_cols = feature_cols
        self.cfg = cfg
        self.log_transform = log_transform

    # -------------------------
    # TRAIN
    # -------------------------
    @classmethod
    def train(cls, df, num_feats, cat_feats, cfg, save_path):

        df = df.dropna(subset=["market_value_eur"])

        X = df[num_feats + cat_feats]
        y = df["market_value_eur"].values

        print("\nTraining rows:", len(df))
        print("Target nulls:", df["market_value_eur"].isna().sum())

        # -------------------------
        # LOG TRANSFORM TARGET
        # -------------------------
        if cfg.get("log_transform_target", True):
            y = np.log1p(y)

        # -------------------------
        # PREPROCESSOR
        # -------------------------
        num_pipeline = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler())
        ])

        cat_pipeline = Pipeline([
            ("imputer", SimpleImputer(strategy="constant", fill_value="Unknown")),
            ("encoder", OneHotEncoder(handle_unknown="ignore"))
        ])

        preprocessor = ColumnTransformer([
            ("num", num_pipeline, num_feats),
            ("cat", cat_pipeline, cat_feats)
        ])

        # -------------------------
        # MODELS (ENHANCED)
        # -------------------------
        models = {
            "ridge": Ridge(alpha=1.0),

            "random_forest": RandomForestRegressor(
                n_estimators=cfg["random_forest"]["n_estimators"],
                max_depth=cfg["random_forest"]["max_depth"],
                min_samples_leaf=cfg["random_forest"]["min_samples_leaf"],
                random_state=cfg["random_forest"]["random_state"],
                n_jobs=-1
            ),

            "xgboost": XGBRegressor(
                n_estimators=cfg["xgboost"]["n_estimators"],
                max_depth=cfg["xgboost"]["max_depth"],
                learning_rate=cfg["xgboost"]["learning_rate"],
                subsample=cfg["xgboost"]["subsample"],
                colsample_bytree=cfg["xgboost"]["colsample_bytree"],
                random_state=cfg["xgboost"]["random_state"],
                objective="reg:squarederror",
                n_jobs=-1,
                verbosity=0
            )
        }

        # -------------------------
        # TRAIN & SELECT BEST MODEL
        # -------------------------
        best_model = None
        best_score = float("inf")
        best_name = None

        for name, model in models.items():

            pipe = Pipeline([
                ("preprocessor", preprocessor),
                ("model", model)
            ])

            pipe.fit(X, y)

            preds = pipe.predict(X)

            if cfg.get("log_transform_target", True):
                preds = np.expm1(preds)
                y_true = np.expm1(y)
            else:
                y_true = y

            rmse = np.sqrt(mean_squared_error(y_true, preds))

            print(f"{name} RMSE: {rmse:,.2f}")

            if rmse < best_score:
                best_score = rmse
                best_model = pipe
                best_name = name

        print("\nBest model:", best_name)

        # -------------------------
        # SAVE MODEL
        # -------------------------
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        joblib.dump(best_model, save_path)

        return cls(
            best_model,
            num_feats + cat_feats,
            cfg,
            cfg.get("log_transform_target", True)
        )

    # -------------------------
    # PREDICT
    # -------------------------
    def predict(self, df):

        preds = self.pipeline.predict(df[self.feature_cols])

        if self.log_transform:
            preds = np.expm1(preds)

        return preds

    # -------------------------
    # EVALUATE
    # -------------------------
    def evaluate(self, df):

        y_true = df["market_value_eur"].values
        y_pred = self.predict(df)

        return {
            "rmse": mean_squared_error(y_true, y_pred, squared=False),
            "mae": mean_absolute_error(y_true, y_pred),
            "r2": r2_score(y_true, y_pred)
        }