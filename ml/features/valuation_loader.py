import pandas as pd
from sqlalchemy.engine import Engine


class ValuationDataLoader:

    def __init__(self, engine: Engine):
        self.engine = engine

    def load_outfield(self):
        return pd.read_sql("SELECT * FROM FOOTBALL_GOLD.TRANSFORMED_VALUATION.MART_PLAYER_VALUATION_OUTFIELD", self.engine)

    def load_gk(self):
        return pd.read_sql("SELECT * FROM FOOTBALL_GOLD.TRANSFORMED_VALUATION.MART_PLAYER_VALUATION_GOALKEEPER", self.engine)