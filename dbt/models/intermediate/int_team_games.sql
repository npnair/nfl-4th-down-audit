-- One row per team and game: who the main QB was, how the run game did, and what the defense allowed.
with games as (
    select game_id, season, season_type, max(home_team) as home_team, max(away_team) as away_team,
           max(home_score) as home_score, max(away_score) as away_score
    from {{ source('raw', 'qb_plays') }}
    group by game_id, season, season_type
),

sides as (
    select game_id, season, season_type, home_team as team, away_team as opponent, away_score as points_against from games
    union all
    select game_id, season, season_type, away_team, home_team, home_score from games
),

-- Touchdowns the opponent's defense or return team scored. The team's own defense was not on the field.
return_tds as (
    select game_id, td_team, count(*) as tds
    from {{ source('raw', 'qb_plays') }}
    where touchdown = 1 and td_team is not null
      and (posteam <> td_team or play_type = 'kickoff')  -- on kickoffs posteam is the receiving team
    group by game_id, td_team
),

qb_games as (
    select game_id, team, qb_id, max(qb) as qb, count(*) as dropbacks, min(play_id) as first_play
    from {{ ref('stg_qb_dropbacks') }}
    group by game_id, team, qb_id
),

-- The main QB is the one with the most dropbacks. The first dropback is not reliable: it can be a trick
-- play, or a starter who was hurt on the first drive.
ranked as (
    select *,
        row_number() over (partition by game_id, team order by dropbacks desc, first_play) as by_dropbacks,
        row_number() over (partition by game_id, team order by first_play)                 as by_first_play
    from qb_games
),

passers as (
    select passer_player_id
    from {{ source('raw', 'qb_plays') }}
    where passer_player_id is not null
    group by passer_player_id
    having count(*) > 100
),

run_game as (
    select r.game_id, r.posteam as team, avg(r.epa) as run_epa
    from {{ source('raw', 'qb_plays') }} r
    left join passers p on p.passer_player_id = r.rusher_player_id
    where r.play_type = 'run' and r.rush_attempt = 1 and r.qb_dropback = 0 and r.two_point_attempt = 0
      and r.epa is not null and r.rusher_player_id is not null
      and p.passer_player_id is null  -- designed QB runs are the QB's own work
    group by r.game_id, r.posteam
)

select
    s.game_id,
    s.season,
    s.season_type,
    s.team,
    s.points_against,
    -- A return touchdown counts as 7, since the extra point is almost always good.
    s.points_against - 7 * coalesce(t.tds, 0)       as points_allowed_by_defense,
    r.run_epa,
    m.qb_id                                         as main_qb_id,
    m.qb                                            as main_qb,
    m.dropbacks                                     as main_qb_dropbacks,
    f.qb                                            as first_dropback_qb,
    f.qb_id = m.qb_id                               as is_first_dropback_main_qb
from sides s
left join return_tds t on t.game_id = s.game_id and t.td_team = s.opponent
left join run_game r on r.game_id = s.game_id and r.team = s.team
left join ranked m on m.game_id = s.game_id and m.team = s.team and m.by_dropbacks = 1
left join ranked f on f.game_id = s.game_id and f.team = s.team and f.by_first_play = 1
