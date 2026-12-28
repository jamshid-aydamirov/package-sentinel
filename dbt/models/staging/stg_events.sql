{{ config(order_by='(project, serial)') }}
-- One clean activity log from two sources: PyPI's historical log, and our own live
-- captures from the moment that log ends. Files and metadata edits are left out here.
with history as (
    select project, serial, event_at, version, event_type,
           if(startsWith(event_type, 'owner_') or startsWith(event_type, 'maintainer_'),
              splitByChar(' ', detail)[3], '') as username
    from {{ source('raw', 'pypi_events') }} final
    where event_type not in ('file_added', 'file_removed', 'metadata_updated')
),

log_end as (select max(serial) as serial, max(event_at) as at from {{ source('raw', 'pypi_events') }}),

live as (
    select * from {{ source('raw', 'release_snapshots') }} final
    where uploaded_at > (select at from log_end)
)

select * from history
union all
select project, last_serial, toDateTime(uploaded_at, 'UTC'), '', 'project_created', ''
from live where first_release_at = uploaded_at
union all
select project, last_serial, toDateTime(uploaded_at, 'UTC'), '', 'owner_added', owners[1]
from live where first_release_at = uploaded_at and notEmpty(owners)
union all
select project, last_serial, toDateTime(uploaded_at, 'UTC'), version, 'release_created', ''
from live
union all
select project, last_serial, toDateTime(observed_at, 'UTC'), '', concat('project_', status), ''
from {{ source('raw', 'project_status') }} final
where observed_at > (select at from log_end)
