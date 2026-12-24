{{ config(severity='warn') }}
-- FTN charts games within a couple of days. A new week can lag, so this
-- only warns. Checks whether a season is missing more than 5% of its dropbacks.
select season, avg(case when is_easy_call is null then 1.0 else 0 end) as share_missing
from {{ ref('stg_qb_dropbacks') }}
group by season
having avg(case when is_easy_call is null then 1.0 else 0 end) > 0.05
