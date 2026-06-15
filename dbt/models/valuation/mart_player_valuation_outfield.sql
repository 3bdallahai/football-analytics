{{ config(materialized='table') }}

WITH ranked AS (

    SELECT
        fos.*,

        ROW_NUMBER() OVER (
            PARTITION BY fos.player_key, fos.season_key
            ORDER BY fos.season_key DESC
        ) AS season_rank

    FROM {{ ref('fact_outfield_stats') }} fos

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
        -- RAW CURRENT SEASON STATS
        -- =========================
        MAX(goals_per_90) AS goals_per_90,
        MAX(assists_per_90) AS assists_per_90,
        MAX(shots_per_90) AS shots_per_90,
        MAX(interceptions) AS interceptions,
        MAX(tackles_won) AS tackles_won,
        MAX(points_per_match) AS points_per_match,
        MAX(goal_difference_per_90) AS goal_difference_per_90,
        MAX(on_off_difference) AS on_off_difference,

        -- =========================
        -- WEIGHTED 3-SEASON STATS
        -- =========================
        SUM(goals_per_90 * w) AS weighted_goals_per_90,
        SUM(assists_per_90 * w) AS weighted_assists_per_90,
        SUM(interceptions * w) AS weighted_interceptions,
        SUM(tackles_won * w) AS weighted_tackles_won,
        SUM(points_per_match * w) AS weighted_points_per_match,
        SUM(goal_difference_per_90 * w) AS weighted_goal_difference_per_90,
        SUM(minutes_played * w) AS weighted_minutes_played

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