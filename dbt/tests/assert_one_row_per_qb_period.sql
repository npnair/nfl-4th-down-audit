-- Each QB appears once per period.
select qb_id, period, count(*) as rows_found
from {{ ref('mart_qb_help') }}
group by qb_id, period
having count(*) > 1
