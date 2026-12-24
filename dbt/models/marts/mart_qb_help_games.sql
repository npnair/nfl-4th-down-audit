-- One row per QB and game with the raw counts behind the help score. The dashboard resamples these
-- games to show how sure each rank is.
select
    d.season,
    d.game_id,
    d.team,
    d.qb_id,
    max(d.qb)                                                      as qb,
    count(*)                                                       as dropbacks,
    sum(d.is_hit)                                                  as hits,
    count(d.is_easy_call)                                          as charted_dropbacks,
    sum(d.is_easy_call)                                            as easy_calls,
    count(d.yac_over_expected)                                     as yac_catches,
    coalesce(sum(d.yac_over_expected), 0)                          as yac_over_expected,
    max(g.run_epa)                                                 as run_epa,
    -- Filled in only for the main QB of a regular season game, so each defense is counted once.
    max(case when g.main_qb_id = d.qb_id and g.season_type = 'REG' then g.points_allowed_by_defense end) as points_allowed
from {{ ref('stg_qb_dropbacks') }} d
join {{ ref('int_team_games') }} g on g.game_id = d.game_id and g.team = d.team
group by d.season, d.game_id, d.team, d.qb_id
