{{ config(order_by='project') }}
-- One row per project that has ever existed on PyPI. Feeds the company risk report.
with facts as (
    select project,
           countIf(event_type = 'release_created') as releases,
           minIf(event_at, event_type = 'release_created') as first_release_at,
           maxIf(event_at, event_type = 'release_created') as last_release_at,
           arraySort(groupArrayIf(event_at, event_type = 'release_created')) as release_times,
           maxIf(event_at, event_type in ('owner_added', 'owner_accepted', 'owner_changed')) as last_owner_change_at,
           countIf(event_type = 'project_quarantined') as quarantines,
           argMaxIf(event_type, serial, event_type in ('project_quarantined', 'project_quarantine_cleared')) as quarantine_state,
           -- By time, not by serial: records from before about 2012 have serials out of order.
           maxIf(event_at, event_type = 'project_removed') as removed_at,
           maxIf(event_at, event_type in ('project_created', 'release_created')) as alive_at
    from {{ ref('stg_events') }} group by project
)
select f.project as project, f.releases as releases, f.first_release_at as first_release_at,
       f.last_release_at as last_release_at,
       -- Days of silence before the latest release: a long gap can mean a taken-over project.
       if(length(release_times) > 1, dateDiff('day', release_times[-2], release_times[-1]), 0) as days_before_last_release,
       f.last_owner_change_at as last_owner_change_at,
       f.quarantine_state = 'project_quarantined' as is_quarantined,
       f.removed_at > f.alive_at as is_removed,
       p.rank as popularity_rank, p.downloads_30d as downloads_30d,
       m.project != '' as is_reported_malicious, m.osv_id as osv_id, m.all_versions as all_versions_malicious
from facts as f
left join {{ ref('stg_popular') }} as p on f.project = p.project
left join {{ ref('stg_malicious') }} as m on f.project = m.project
