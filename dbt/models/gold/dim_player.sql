{{ config(
    materialized='table'
) }}

/*
  dim_player
  Sources: stg_players, dim_player_bridge

  FIX (Bug 3 / Bug 5): The original model ran QUALIFY over ALL rows in
  stg_players, including junior competition rows. For Arsenal players in
  2025-2026, the Jr.PL2 row was the most recent, so QUALIFY selected it —
  giving each player a junior competition context, potentially NULL positions,
  and wrong stats as their "latest" record.

  We now apply the same first-team competition filter used in dim_club BEFORE
  the QUALIFY, so the window only considers senior rows. The player's most
  recent *senior* season is selected, not their most recent row overall.
*/

WITH first_team_rows AS (

    SELECT *
    FROM {{ ref('stg_players') }}
    WHERE competition NOT ILIKE '%U19%'
      AND competition NOT ILIKE '%U18%'
      AND competition NOT ILIKE '%U17%'
      AND competition NOT ILIKE '%U23%'
      AND competition NOT ILIKE '%Jr.%'
      AND competition NOT ILIKE '%Youth%'
      AND competition NOT ILIKE '%Reserve%'
      AND competition NOT ILIKE '%PL2%'
      AND competition IS NOT NULL

),

latest_player AS (

    /*
      One row per player — the most recent senior season.
      Ties (same player, same season, different clubs) are broken by club
      alphabetically; this is arbitrary but deterministic.
    */
    SELECT *
    FROM first_team_rows
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY player_name
        ORDER BY season DESC, club ASC
    ) = 1

),

bridge AS (

    SELECT *
    FROM {{ ref('dim_player_bridge') }}

),

parsed AS (

    SELECT
        lp.*,

        b.canonical_player_key,

        -- Normalise position string: remove parentheses/commas, lowercase, no spaces
        LOWER(
            REGEXP_REPLACE(
                REGEXP_REPLACE(UPPER(TRIM(lp.player_position)), '[\\(\\),]', ''),
                '\\s+', ''
            )
        ) AS pos_norm,

        -- Extract the detail sub-positions inside parentheses, e.g. "(AM, SS)"
        REGEXP_SUBSTR(
            UPPER(TRIM(lp.player_position)),
            '\\((.*?)\\)',
            1, 1, 'e', 1
        ) AS raw_details

    FROM latest_player lp

    LEFT JOIN bridge b
        ON UPPER(TRIM(lp.player_name)) = UPPER(TRIM(b.canonical_player_name))

)

SELECT

    COALESCE(
        canonical_player_key,
        MD5(UPPER(TRIM(player_name)))
    )                           AS player_key,

    player_name,
    preferred_foot,
    national_team,
    height_cm,
    weight_kg,

    /* ─────────────────────────
       PRIMARY POSITION (order-based: first listed = primary)
    ───────────────────────── */
    CASE

        WHEN pos_norm LIKE 'gk%' THEN 'GK'

        WHEN
            (CASE WHEN pos_norm LIKE '%fw%' THEN POSITION('fw' IN pos_norm) ELSE 9999 END)
            <
            LEAST(
                CASE WHEN pos_norm LIKE '%mf%' THEN POSITION('mf' IN pos_norm) ELSE 9999 END,
                CASE WHEN pos_norm LIKE '%df%' THEN POSITION('df' IN pos_norm) ELSE 9999 END
            )
        THEN 'FW'

        WHEN
            (CASE WHEN pos_norm LIKE '%mf%' THEN POSITION('mf' IN pos_norm) ELSE 9999 END)
            <
            CASE WHEN pos_norm LIKE '%df%' THEN POSITION('df' IN pos_norm) ELSE 9999 END
        THEN 'MF'

        WHEN pos_norm LIKE '%df%' THEN 'DF'

        ELSE 'UNKNOWN'

    END AS primary_position,

    /* ─────────────────────────
       SECONDARY POSITION (remaining roles after primary)
    ───────────────────────── */
    CASE

        WHEN pos_norm LIKE 'gk%' THEN NULL

        WHEN
            (CASE WHEN pos_norm LIKE '%fw%' THEN POSITION('fw' IN pos_norm) ELSE 9999 END)
            <
            LEAST(
                CASE WHEN pos_norm LIKE '%mf%' THEN POSITION('mf' IN pos_norm) ELSE 9999 END,
                CASE WHEN pos_norm LIKE '%df%' THEN POSITION('df' IN pos_norm) ELSE 9999 END
            )
        THEN
            CASE
                WHEN pos_norm LIKE '%mf%' THEN 'MF'
                WHEN pos_norm LIKE '%df%' THEN 'DF'
                ELSE NULL
            END

        WHEN
            (CASE WHEN pos_norm LIKE '%mf%' THEN POSITION('mf' IN pos_norm) ELSE 9999 END)
            <
            CASE WHEN pos_norm LIKE '%df%' THEN POSITION('df' IN pos_norm) ELSE 9999 END
        THEN
            CASE
                WHEN pos_norm LIKE '%fw%' THEN 'FW'
                WHEN pos_norm LIKE '%df%' THEN 'DF'
                ELSE NULL
            END

        WHEN pos_norm LIKE '%df%' THEN
            CASE
                WHEN pos_norm LIKE '%fw%' THEN 'FW'
                WHEN pos_norm LIKE '%mf%' THEN 'MF'
                ELSE NULL
            END

        ELSE NULL

    END AS secondary_position,

    /* ─────────────────────────
       POSITION DETAILS (cleaned sub-position codes)
    ───────────────────────── */
    NULLIF(
        REPLACE(
            REPLACE(
                REPLACE(
                    COALESCE(raw_details, ''),
                    ',', '|'
                ),
                ' ', ''
            ),
            '-', '|'
        ),
        ''
    ) AS position_details,

    -- Expose the season this record was sourced from for traceability
    season          AS latest_senior_season,
    club            AS latest_senior_club,
    competition     AS latest_senior_competition

FROM parsed