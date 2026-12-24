-- QB Help Score: how much help each QB gets from his defense, blocking, play calls, receivers and run game.
-- One row per QB and period (each season, and the latest three seasons together).
-- 100 is the most help in every category, 0 the least. It does not say who is good.
with latest as (select max(season) as latest_season from {{ ref('mart_qb_help_games') }}),

season_weeks as (
    select season, max(week) as weeks_played from {{ ref('stg_qb_dropbacks') }} where season_type = 'REG' group by season
),

periods as (
    select cast(season as {{ dbt.type_string() }}) as period, season as first_season, season as last_season,
           -- Early in a season nobody has the full minimum yet, so it grows with the weeks played.
           least({{ var('qb_help_min_season') }}, 16 * weeks_played) as min_dropbacks
    from season_weeks
    union all
    select cast(latest_season - 2 as {{ dbt.type_string() }}) || '-' || cast(latest_season as {{ dbt.type_string() }}),
           latest_season - 2, latest_season, {{ var('qb_help_min_window') }}
    from latest
),

-- The middle run game in each period, written with row_number so it runs on both warehouses.
run_order as (
    select p.period, g.run_epa,
           row_number() over (partition by p.period order by g.run_epa) as rn,
           count(*) over (partition by p.period)                        as n
    from periods p
    join {{ ref('int_team_games') }} g on g.season between p.first_season and p.last_season
    where g.run_epa is not null
),

run_median as (
    select period, avg(run_epa) as median_run_epa
    from run_order
    where 2 * rn between n and n + 2
    group by period
),

totals as (
    select
        p.period, p.first_season, p.last_season, g.qb_id,
        max(g.qb)                                                  as qb,
        string_agg(distinct g.team, '/')                           as teams,
        count(*)                                                   as games,
        sum(g.dropbacks)                                           as dropbacks,
        max(m.median_run_epa)                                      as median_run_epa,
        avg(g.points_allowed)                                      as points_allowed,
        100.0 * sum(g.hits) / sum(g.dropbacks)                     as hit_rate,
        100.0 * sum(g.easy_calls) / nullif(sum(g.charted_dropbacks), 0) as easy_call_rate,
        1.0 * sum(g.yac_over_expected) / nullif(sum(g.yac_catches), 0)  as yac_over_expected,
        100.0 * sum(case when g.run_epa >= m.median_run_epa then g.dropbacks else 0 end)
              / nullif(sum(case when g.run_epa is not null then g.dropbacks end), 0) as good_run_game_rate
    from periods p
    join {{ ref('mart_qb_help_games') }} g on g.season between p.first_season and p.last_season
    join run_median m on m.period = p.period
    group by p.period, p.first_season, p.last_season, p.min_dropbacks, g.qb_id
    having sum(g.dropbacks) >= p.min_dropbacks and count(g.points_allowed) > 0
),

ranked as (
    select *,
        count(*) over (partition by period)                                     as qbs,
        rank() over (partition by period order by points_allowed)               as defense_rank,
        rank() over (partition by period order by hit_rate)                     as protection_rank,
        rank() over (partition by period order by easy_call_rate desc)          as play_calls_rank,
        rank() over (partition by period order by yac_over_expected desc)       as receivers_rank,
        rank() over (partition by period order by good_run_game_rate desc)      as run_game_rank
    from totals
),

scored as (
    select *,
        100.0 * (qbs - (defense_rank + protection_rank + play_calls_rank + receivers_rank + run_game_rank) / 5.0)
            / nullif(qbs - 1, 0) as raw_score
    from ranked
)

select
    period, first_season, last_season, qb_id, qb, teams, games, dropbacks, qbs, median_run_epa,
    {{ round_to('raw_score', 1) }}                                 as help_score,
    rank() over (partition by period order by raw_score desc)      as help_rank,
    {{ round_to('points_allowed', 1) }}                            as points_allowed,
    {{ round_to('hit_rate', 1) }}                                  as hit_rate,
    {{ round_to('easy_call_rate', 1) }}                            as easy_call_rate,
    {{ round_to('yac_over_expected', 2) }}                         as yac_over_expected,
    {{ round_to('good_run_game_rate', 1) }}                        as good_run_game_rate,
    defense_rank, protection_rank, play_calls_rank, receivers_rank, run_game_rank
from scored
