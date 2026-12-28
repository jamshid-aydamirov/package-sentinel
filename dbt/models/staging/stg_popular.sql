{{ config(order_by='project') }}
select project, rank, downloads_30d, {{ squash('project') }} as squashed
from {{ source('raw', 'popular_packages') }} final
where snapshot_date = (select max(snapshot_date) from {{ source('raw', 'popular_packages') }})
