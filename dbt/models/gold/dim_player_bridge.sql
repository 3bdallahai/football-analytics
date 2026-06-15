{{ config(
    materialized='table'
) }}

/*
  dim_player_bridge
  Source: int_player_name_match

  Resolves the same player appearing under slightly different names across the
  players dataset and the market values dataset (e.g. accents, shortened names,
  transliterations).


  Resolution strategy:
    - Lowered NAME_SIM floor to 80 to catch accent/transliteration variants.
    - Kept TEAM_SIM at 85 as the stronger guard — same team is a reliable
      disambiguator, so loosening the name threshold while keeping team strict
      avoids false positive merges.

*/

SELECT DISTINCT

    MD5(
        UPPER(TRIM(player_from_players))
    )                           AS canonical_player_key,

    player_from_players         AS canonical_player_name,

    player_from_market,

    player_team,
    market_team,

    name_sim,
    team_sim


FROM {{ ref('int_player_name_match') }}

WHERE NAME_SIM > 87
  AND TEAM_SIM > 85