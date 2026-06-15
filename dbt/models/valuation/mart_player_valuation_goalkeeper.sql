{{ config(materialized='table') }}

WITH ranked AS (

    SELECT
        gk.*,

        ROW_NUMBER() OVER (
            PARTITION BY gk.player_key, gk.season_key
            ORDER BY gk.season_key DESC
        ) AS season_rank

    FROM {{ ref('fact_goalkeeper_stats') }} gk

),

weighted AS (

    SELECT
        *,

        CASE
            WHEN season_rank = 1 THEN 0.6
            WHEN season_rank = 2 THEN 0.3
            WHEN season_rank = 3 THEN 0.1
            ELSE 0
        END AS w

    FROM ranked
    WHERE season_rank <= 3

),

agg AS (

    SELECT

        player_key,
        club_key,
        season_key,

        -- =========================
        -- RAW GK STATS
        -- =========================
        MAX(goals_conceded_per_90) AS goals_conceded_per_90,
        MAX(save_percentage) AS save_percentage,
        MAX(clean_sheet_percentage) AS clean_sheet_percentage,
        MAX(saves) AS saves,
        MAX(shots_on_target_against) AS shots_on_target_against,
        MAX(points_per_match) AS points_per_match,
        MAX(goal_difference_per_90) AS goal_difference_per_90,
        MAX(on_off_difference) AS on_off_difference,

        -- =========================
        -- WEIGHTED GK FEATURES
        -- =========================
        SUM(goals_conceded_per_90 * w) AS weighted_goals_conceded_per_90,
        SUM(save_percentage * w) AS weighted_save_percentage,
        SUM(clean_sheet_percentage * w) AS weighted_clean_sheet_percentage,
        SUM(saves * w) AS weighted_saves,
        SUM(on_off_difference * w) AS weighted_on_off_difference,
        SUM(goal_difference_per_90 * w) AS weighted_goal_difference_per_90

    FROM weighted
    GROUP BY player_key, club_key, season_key

),

final AS (

    SELECT

        a.*,

        -- =========================
        -- PLAYER DIMENSIONS
        -- =========================
        dp.player_name,
        dp.primary_position,
        dp.secondary_position,
        dp.position_details,
        dp.preferred_foot,
        dp.national_team,
        dp.height_cm,
        dp.weight_kg,

        -- =========================
        -- CLUB DIMENSIONS
        -- =========================
        dc.club_name,
        dc.club_country,
        dc.competition,
        dc.club_strength_index,
        dc.league_strength_index,
        dc.country_strength_index,

        -- =========================
        -- TARGET
        -- =========================
        mv.age,
        mv.market_value_eur

    FROM agg a

    LEFT JOIN {{ ref('dim_player') }} dp
        ON a.player_key = dp.player_key

    LEFT JOIN {{ ref('dim_club') }} dc
        ON a.club_key = dc.club_key

    LEFT JOIN (
        SELECT *
        FROM {{ ref('fact_market_value_history') }}
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY player_key, season_key
            ORDER BY valuation_date DESC
        ) = 1
    ) mv
        ON a.player_key = mv.player_key
        AND a.season_key = mv.season_key

)

SELECT * FROM final