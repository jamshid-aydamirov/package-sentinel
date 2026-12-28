{{ config(order_by='(project, created_serial)') }}
-- One row per time a name was registered. A name can be registered, removed and taken again
-- by somebody else, and those are different packages as far as risk is concerned.
with creations as (
    select project, serial as created_serial, event_at as created_at,
           row_number() over (partition by project order by serial) - 1 as earlier_registrations,
           leadInFrame(serial, 1, toUInt64(18446744073709551615)) over
               (partition by project order by serial
                rows between unbounded preceding and unbounded following) as next_serial
    from (select project, serial, min(event_at) as event_at from {{ ref('stg_events') }}
          where event_type = 'project_created' group by project, serial)
),

recent as (select * from creations where created_at >= toDateTime('{{ var("score_from") }}', 'UTC')),

events as (
    select e.*, r.created_serial
    from {{ ref('stg_events') }} as e
    inner join recent as r on e.project = r.project
    where e.serial >= r.created_serial and e.serial < r.next_serial
),

lifecycle as (
    select project, created_serial,
           argMinIf(username, serial, event_type = 'owner_added') as owner,
           countIf(event_type = 'release_created') > 0 as has_release,
           minIf(event_at, event_type = 'release_created') as first_release_at,
           argMinIf(version, serial, event_type = 'release_created') as first_version,
           countIf(event_type = 'project_quarantined') as quarantines,
           minIf(event_at, event_type = 'project_quarantined') as quarantined_at,
           maxIf(serial, event_type = 'project_quarantined') as last_quarantine,
           maxIf(serial, event_type = 'project_quarantine_cleared') as last_cleared,
           countIf(event_type = 'project_removed') as removals,
           minIf(event_at, event_type = 'project_removed') as removed_at
    from events group by project, created_serial
)

select r.project as project, r.created_serial as created_serial, r.created_at as created_at,
       r.next_serial as next_serial, r.earlier_registrations as earlier_registrations,
       l.owner as owner, l.first_release_at as first_release_at, l.first_version as first_version,
       l.first_release_at + interval {{ var('decision_minutes') }} minute as decided_at,
       l.quarantines > 0 and l.last_quarantine > l.last_cleared as is_quarantined,
       l.quarantines > 0 and l.last_quarantine <= l.last_cleared as was_cleared,
       if(l.quarantines > 0, l.quarantined_at, null) as quarantined_at,
       if(l.removals > 0, l.removed_at, null) as removed_at
from recent as r
inner join lifecycle as l on r.project = l.project and r.created_serial = l.created_serial
where l.has_release
