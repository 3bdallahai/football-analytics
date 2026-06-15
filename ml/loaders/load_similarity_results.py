"""
load_similarity_results.py
--------------------------
Generate similarity results for all eligible players (>= 900 minutes)
and load them into Snowflake staging for DBT transformation.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

import pandas as pd

from snowflake_writer import write_to_staging
from similarity_predict import load_engine


logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


# -------------------------------------------------------
# Helpers
# -------------------------------------------------------

def make_similarity_id(source_player_key: int, similar_player_key: int, model_version: str) -> str:
    raw = f"{source_player_key}|{similar_player_key}|{model_version}"
    return hashlib.sha256(raw.encode()).hexdigest()


def run_similarity_for_position(
    player_position: str,
    model_version: str,
    top_n: int = 5,
    min_minutes: int = 900,
) -> pd.DataFrame:

    engine = load_engine(player_position)
    created_at = datetime.now(timezone.utc)

    eligible_players = engine.df.loc[
        engine.df["minutes_played"] >= min_minutes
    ]

    rows = []

    for player in eligible_players.itertuples():

        results = engine.get_similar(player.player_name, top_n=top_n)

        for rank, sim in enumerate(results.itertuples(index=False), start=1):

            match = engine.df.loc[
                engine.df["player_name"] == sim.player_name
            ]

            if match.empty:
                continue

            similar_key = int(match["player_key"].iloc[0])

            rows.append({
                "similarity_id": make_similarity_id(
                    int(player.player_key),
                    similar_key,
                    model_version,
                ),
                "source_player_key": int(player.player_key),
                "source_player_name": player.player_name,
                "similar_player_key": similar_key,
                "similar_player_name": sim.player_name,
                "position_group": player_position,
                "similarity_score": float(sim.similarity_score),
                "similarity_rank": rank,
                "model_version": model_version,
                "created_at": created_at,
            })

    return pd.DataFrame(rows)


# -------------------------------------------------------
# Main
# -------------------------------------------------------

def main():

    MODEL_VERSION = "1.0.0"
    TOP_N = 5
    MIN_MINUTES = 900

    all_dfs = []

    for position in ["GK", "DF", "MF", "FW"]:

        df = run_similarity_for_position(
            player_position=position,
            model_version=MODEL_VERSION,
            top_n=TOP_N,
            min_minutes=MIN_MINUTES,
        )

        all_dfs.append(df)

    final_df = pd.concat(all_dfs, ignore_index=True)

    logger.info("Total similarity rows: %d", len(final_df))

    write_to_staging(
        df=final_df,
        table_name="STG_PLAYER_SIMILARITY",
        overwrite=True,
    )

    logger.info("Loaded to Snowflake staging: STG_PLAYER_SIMILARITY")


if __name__ == "__main__":
    main()