{{ config(order_by='project') }}
select project, min(published_at) as reported_at, any(osv_id) as osv_id, any(all_versions) as all_versions
from {{ source('raw', 'malicious_packages') }} final
group by project
