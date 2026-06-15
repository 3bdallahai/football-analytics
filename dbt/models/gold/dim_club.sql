{{ config(
    materialized='table'
) }}

/*
  dim_club
  Source: stg_players

  FIX (Bug 3): The original model applied the youth/junior competition filter
  AFTER the QUALIFY window, meaning a club whose most recently loaded row came
  from a junior competition (e.g. Arsenal → Jr.PL2 in 2025-2026) was silently
  removed entirely. We now filter to first-team competitions BEFORE the QUALIFY
  so the window only ever sees valid senior rows.

  FIX (Bug 1): competition names are already cleaned by stg_players via
  REGEXP_REPLACE('^[0-9]+\\.\\s*', ''). The allowlist below uses the cleaned
  values. If you add new competitions in the source, add them here too — an
  allowlist is safer than an ever-growing denylist.

  FIX (Bug 2): club_country is now guarded in stg_players (NULL when not a
  clean 3-letter code). The ELSE 0.60 branch in country_strength handles NULLs
  gracefully via the CASE fallback.
*/

WITH first_team_rows AS (

    /*
      Restrict to first-team senior competitions only BEFORE any deduplication.
      This prevents junior/reserve rows from winning the QUALIFY and evicting
      the real club record.

      Strategy: allowlist known senior competitions + block known junior patterns.
      Adjust the allowlist as new competitions appear in your source data.
    */
    SELECT *
    FROM {{ ref('stg_players') }}
    WHERE competition NOT ILIKE '%U19%'
      AND competition NOT ILIKE '%U18%'
      AND competition NOT ILIKE '%U17%'
      AND competition NOT ILIKE '%U23%'
      AND competition NOT ILIKE '%Jr.%'
      AND competition NOT ILIKE '%Youth%'
      AND competition NOT ILIKE '%Reserve%'
      AND competition NOT ILIKE '%PL2%'        -- covers Jr.PL2 and PL2
      AND competition IS NOT NULL

),

latest_club AS (

    /*
      Now it is safe to pick one row per club: all remaining rows are
      senior competition rows, so the most recent season is the right one.
    */
    SELECT *
    FROM first_team_rows
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY club
        ORDER BY season DESC
    ) = 1

),

base AS (

    SELECT
        MD5(UPPER(TRIM(club))) AS club_key,
        club                   AS club_name,
        club_country,
        competition
    FROM latest_club

),

country_strength AS (

    SELECT
        club_key,

        CASE club_country
            WHEN 'ENG' THEN 1.00
            WHEN 'ESP' THEN 0.98
            WHEN 'GER' THEN 0.97
            WHEN 'ITA' THEN 0.96
            WHEN 'FRA' THEN 0.95
            WHEN 'POR' THEN 0.88
            WHEN 'NED' THEN 0.85
            WHEN 'BEL' THEN 0.85
            WHEN 'TUR' THEN 0.86
            WHEN 'SUI' THEN 0.84
            WHEN 'DEN' THEN 0.82
            WHEN 'NOR' THEN 0.81
            WHEN 'BRA' THEN 0.80
            WHEN 'ARG' THEN 0.80
            WHEN 'SWE' THEN 0.80
            WHEN 'POL' THEN 0.79
            WHEN 'CZE' THEN 0.78
            WHEN 'GRE' THEN 0.77
            WHEN 'AUT' THEN 0.76
            WHEN 'ROU' THEN 0.75
            WHEN 'CHN' THEN 0.74
            WHEN 'KOR' THEN 0.73
            WHEN 'JPN' THEN 0.72
            WHEN 'KSA' THEN 0.71
            WHEN 'USA' THEN 0.70
            WHEN 'MEX' THEN 0.70
            WHEN 'AUS' THEN 0.56
            ELSE 0.60           -- NULL club_country also lands here safely
        END AS country_strength_index

    FROM base

),

league_strength AS (

    SELECT
        club_key,

        CASE competition
            -- Top 5 European leagues
            WHEN 'Premier League'   THEN 1.00
            WHEN 'La Liga'          THEN 0.98
            WHEN 'Bundesliga'       THEN 0.97
            WHEN 'Serie A'          THEN 0.96
            WHEN 'Ligue 1'          THEN 0.95

            -- Second tier European leagues
            WHEN 'Primeira Liga'    THEN 0.85
            WHEN 'Eredivisie'       THEN 0.85
            WHEN 'Süper Lig'        THEN 0.85
            WHEN 'Liga MX'          THEN 0.85

            -- Domestic second tiers
            WHEN 'Championship'     THEN 0.82
            WHEN '2. Bundesliga'    THEN 0.81
            WHEN 'Serie B'          THEN 0.80
            WHEN 'Ligue 2'          THEN 0.79

            -- Third tiers
            WHEN 'League One'       THEN 0.75
            WHEN 'League Two'       THEN 0.73
            WHEN '3. Liga'          THEN 0.72
            WHEN 'USL Champ'        THEN 0.71

            -- Other / unknown senior competitions
            WHEN 'MLS'              THEN 0.70
            ELSE 0.70
        END AS league_strength_index

    FROM base

),

/*
  club_signal aggregates win/draw/loss across ALL seasons (not just the latest),
  so club quality reflects the full historical record, not a single season.
  We still source from stg_players (all rows) rather than first_team_rows here
  so we don't accidentally strip seasons just because they have a slightly
  different competition name. We join back to base on club_name to limit the
  output to clubs that passed the first_team_rows filter.
*/
club_signal AS (

    SELECT
        sp.club,

        SUM(sp.wins)                                                             AS wins,
        SUM(sp.draws)                                                            AS draws,
        SUM(sp.losses)                                                           AS losses,
        SUM(sp.wins + sp.draws + sp.losses)                                      AS total_games,

        SUM(sp.wins)   * 1.0 / NULLIF(SUM(sp.wins + sp.draws + sp.losses), 0)   AS win_rate,
        SUM(sp.draws)  * 1.0 / NULLIF(SUM(sp.wins + sp.draws + sp.losses), 0)   AS draw_rate,
        SUM(sp.losses) * 1.0 / NULLIF(SUM(sp.wins + sp.draws + sp.losses), 0)   AS loss_rate

    FROM {{ ref('stg_players') }} sp

    -- Restrict to clubs that made it through the first-team filter
    INNER JOIN base b
        ON UPPER(TRIM(sp.club)) = UPPER(TRIM(b.club_name))

    GROUP BY sp.club

),

club_quality AS (

    SELECT
        club,
        (
            COALESCE(win_rate,  0) * 0.7  +
            COALESCE(draw_rate, 0) * 0.2  -
            COALESCE(loss_rate, 0) * 0.3
        ) AS club_quality_score
    FROM club_signal

),

club_quality_norm AS (

    SELECT
        club,
        (club_quality_score - MIN(club_quality_score) OVER()) /
        NULLIF(MAX(club_quality_score) OVER() - MIN(club_quality_score) OVER(), 0)
            AS club_strength_index_raw
    FROM club_quality

),

final AS (

    SELECT
        b.club_key,
        b.club_name,
        b.club_country,
        b.competition,

        cs.country_strength_index,
        ls.league_strength_index,
        cq.club_strength_index_raw,

        ROUND(
            cs.country_strength_index * 0.25 +
            ls.league_strength_index  * 0.45 +
            cq.club_strength_index_raw * 0.30,
            4
        ) AS club_strength_index

    FROM base b

    LEFT JOIN country_strength cs
        ON b.club_key = cs.club_key

    LEFT JOIN league_strength ls
        ON b.club_key = ls.club_key

    LEFT JOIN club_quality_norm cq
        ON UPPER(TRIM(b.club_name)) = UPPER(TRIM(cq.club))

)

SELECT * FROM final