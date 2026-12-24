-- One row per dropback since 2022 (scrambles and playoffs included, two point tries excluded).
select
    season,
    season_type,
    week,
    game_id,
    play_id,
    posteam                                                        as team,
    coalesce(passer_player_id, rusher_player_id)                   as qb_id,
    coalesce(passer_player_name, rusher_player_name)               as qb,
    qb_epa,
    case when qb_hit = 1 or sack = 1 then 1 else 0 end             as is_hit,
    -- Play calls that make a throw easier. Null when FTN has not charted the play.
    case when is_play_action = 1 or is_screen_pass = 1 or is_rpo = 1 then 1
         when is_play_action is not null then 0 end                as is_easy_call,
    -- Yards the receiver gained beyond what is expected from where he caught it.
    case when complete_pass = 1 then yards_after_catch - xyac_mean_yardage end as yac_over_expected
from {{ source('raw', 'qb_plays') }}
where qb_dropback = 1
  and qb_epa is not null
  and two_point_attempt = 0
  and play_type in ('pass', 'run')
  and coalesce(passer_player_id, rusher_player_id) is not null
