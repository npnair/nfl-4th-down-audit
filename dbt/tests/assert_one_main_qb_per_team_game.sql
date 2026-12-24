-- Every team has exactly one row, and one main QB, in every game.
select game_id, team, count(*) as rows_found, count(main_qb_id) as qbs_found
from {{ ref('int_team_games') }}
group by game_id, team
having count(*) <> 1 or count(main_qb_id) <> 1
