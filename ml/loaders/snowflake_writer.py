"""
snowflake_writer.py
-------------------
Shared Snowflake write utility used by all ML loaders.

Handles:
  - Connection pooling via snowflake-connector-python
  - Batch upsert using MERGE INTO (idempotent re-runs)
  - Silver staging table creation if absent
"""

from __future__ import annotations

import logging
import os
from typing import Any

import pandas as pd
import snowflake.connector
from snowflake.connector.pandas_tools import write_pandas

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def get_snowflake_connection() -> snowflake.connector.SnowflakeConnection:
    """
    Build a Snowflake connection from environment variables.

    Required env vars:
        SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PASSWORD,
        SNOWFLAKE_DATABASE, SNOWFLAKE_SCHEMA, SNOWFLAKE_WAREHOUSE, SNOWFLAKE_ROLE
    """
    return snowflake.connector.connect(
        account   = os.environ["SNOWFLAKE_ACCOUNT"],
        user      = os.environ["SNOWFLAKE_USER"],
        password  = os.environ["SNOWFLAKE_PASSWORD"],
        database  = os.environ.get("SNOWFLAKE_DATABASE", "ANALYTICS"),
        schema    = os.environ.get("SNOWFLAKE_SCHEMA",   "SILVER"),
        warehouse = os.environ.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
        role      = os.environ.get("SNOWFLAKE_ROLE",     "TRANSFORMER"),
    )


# ---------------------------------------------------------------------------
# Generic staging writer
# ---------------------------------------------------------------------------

def write_to_staging(
    df: pd.DataFrame,
    table_name: str,
    *,
    database: str = "ANALYTICS",
    schema: str   = "SILVER",
    overwrite: bool = False,
) -> None:
    """
    Write *df* to a Snowflake Silver staging table using write_pandas.

    Parameters
    ----------
    df         : DataFrame whose columns exactly match the target table.
    table_name : Unqualified table name, e.g. 'STG_MARKET_VALUE_PREDICTIONS'.
    database   : Snowflake database (default ANALYTICS).
    schema     : Snowflake schema (default SILVER).
    overwrite  : When True, TRUNCATE before load (full refresh).
                 When False, append (incremental).
    """
    conn = get_snowflake_connection()
    try:
        # Snowflake column names must be upper-cased
        df = df.copy()
        df.columns = [c.upper() for c in df.columns]

        success, nchunks, nrows, _ = write_pandas(
            conn           = conn,
            df             = df,
            table_name     = table_name,
            database       = database,
            schema         = schema,
            overwrite      = overwrite,
            auto_create_table = True,   # creates Silver staging table if absent
            quote_identifiers = False,
        )
        logger.info(
            "Wrote %d rows to %s.%s.%s in %d chunk(s). Success=%s",
            nrows, database, schema, table_name, nchunks, success,
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Merge helper (for idempotent upserts into Gold tables)
# ---------------------------------------------------------------------------

def execute_merge(
    conn: snowflake.connector.SnowflakeConnection,
    target: str,
    source: str,
    join_keys: list[str],
    update_cols: list[str],
    insert_cols: list[str],
) -> None:
    """
    Execute a MERGE INTO statement.

    Parameters
    ----------
    target      : Fully qualified target table, e.g. 'ANALYTICS.GOLD.FACT_MODEL_RUNS'.
    source      : Fully qualified source/staging table.
    join_keys   : Columns used in the ON clause.
    update_cols : Columns to SET when a match is found.
    insert_cols : Columns to INSERT when no match is found.
    """
    on_clause = " AND ".join(
        f"tgt.{k} = src.{k}" for k in join_keys
    )
    set_clause = ", ".join(
        f"tgt.{c} = src.{c}" for c in update_cols
    )
    col_list = ", ".join(insert_cols)
    val_list = ", ".join(f"src.{c}" for c in insert_cols)

    sql = f"""
        MERGE INTO {target} AS tgt
        USING {source}      AS src
           ON {on_clause}
        WHEN MATCHED THEN
            UPDATE SET {set_clause}
        WHEN NOT MATCHED THEN
            INSERT ({col_list})
            VALUES ({val_list})
    """
    logger.debug("Executing MERGE:\n%s", sql)
    conn.cursor().execute(sql)
    logger.info("MERGE into %s complete.", target)