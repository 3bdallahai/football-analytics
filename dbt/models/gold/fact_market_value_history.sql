{{ config(
    materialized='table'
) }}

WITH market_values AS (

    SELECT *
    FROM {{ ref('stg_market_values') }}

),

bridge AS (

    SELECT *
    FROM {{ ref('dim_player_bridge') }}

),

dim_player AS (

    SELECT *
    FROM {{ ref('dim_player') }}

),

dim_season AS (

    SELECT *
    FROM {{ ref('dim_season') }}

)

SELECT

    dp.player_key,

    ds.season_key,

    -- mv.player_name AS market_player_name,

    -- COALESCE(
    --     b.canonical_player_name,
    --     mv.player_name
    -- ) AS canonical_player_name,


    mv.valuation_date,

    mv.age,

    mv.market_value_eur,



FROM market_values mv

LEFT JOIN bridge b
    ON mv.player_name = b.player_from_market

LEFT JOIN dim_player dp
    ON COALESCE(
           b.canonical_player_name,
           mv.player_name
       ) = dp.player_name

LEFT JOIN dim_season ds
    ON mv.season = ds.season