import joblib
import yaml


class ValuationService:

    def __init__(self, cfg_path="ml/config/valuation.yaml"):
        self.cfg = yaml.safe_load(open(cfg_path))

        self.outfield_model = joblib.load(self.cfg["artifacts"]["outfield_pipeline"])
        self.gk_model = joblib.load(self.cfg["artifacts"]["gk_pipeline"])

    def predict(self, df):

        results = []

        for _, row in df.iterrows():

            if str(row["primary_position"]).upper() in ["GK", "GOALKEEPER"]:
                model = self.gk_model
            else:
                model = self.outfield_model

            pred = model.predict(row.to_frame().T)[0]
            results.append(pred)

        return results