{{ config(order_by='(project, created_serial)') }}
-- What was uploaded in the first minutes.
select l.project as project, l.created_serial as created_serial,
       uniqExactIf(e.version, e.event_type = 'release_created') as early_releases,
       countIf(e.event_type = 'file_added') as early_files,
       countIf(startsWith(e.detail, 'add source file')) > 0 as has_source,
       countIf(e.event_type = 'file_added' and not startsWith(e.detail, 'add source file')) > 0 as has_wheel,
       countIf(endsWith(e.detail, '.whl') and not endsWith(e.detail, '-any.whl')) > 0 as has_binary
from {{ ref('int_launches') }} as l
inner join (
    select project, serial, event_at, version, event_type, detail
    from {{ source('raw', 'pypi_events') }} final
    where event_type in ('file_added', 'release_created')
      and event_at >= toDateTime('{{ var("score_from") }}', 'UTC')
    union all
    select project, last_serial, toDateTime(uploaded_at, 'UTC'), version, 'release_created', ''
    from {{ source('raw', 'release_snapshots') }} final
    where uploaded_at > (select max(event_at) from {{ source('raw', 'pypi_events') }})
    union all
    select project, last_serial, toDateTime(uploaded_at, 'UTC'), version, 'file_added', arrayJoin(
        arrayConcat(if(has_sdist, ['add source file'], []), if(has_wheel, ['add file x-any.whl'], [])))
    from {{ source('raw', 'release_snapshots') }} final
    where uploaded_at > (select max(event_at) from {{ source('raw', 'pypi_events') }})
) as e on l.project = e.project
where e.serial >= l.created_serial and e.serial < l.next_serial and e.event_at <= l.decided_at
group by l.project, l.created_serial
