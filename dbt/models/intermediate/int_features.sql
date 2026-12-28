{{ config(order_by='(project, created_serial)') }}
-- Everything known about a package at its decision moment, one row per package.
select l.project as project, l.created_serial as created_serial, l.owner as owner,
       l.created_at as created_at, l.decided_at as decided_at, l.first_version as first_version,
       l.earlier_registrations as earlier_registrations,
       toUInt32OrZero(splitByChar('.', l.first_version)[1]) as first_major,
       splitByChar('-', l.project) as words,
       f.early_releases as early_releases, f.has_source as has_source,
       f.has_wheel as has_wheel, f.has_binary as has_binary,
       o.owner_age_hours as owner_age_hours, o.owner_earlier_projects as owner_earlier_projects,
       o.owner_projects_24h as owner_projects_24h,
       o.owner_known_bad as owner_known_bad, o.alias_known_bad as alias_known_bad,
       w.word_risk as word_risk,
       k.imitates as imitates, k.imitates_rank as imitates_rank, k.distance as imitates_distance
from {{ ref('int_launches') }} as l
inner join {{ ref('int_launch_files') }} as f
    on l.project = f.project and l.created_serial = f.created_serial
inner join {{ ref('int_owner_activity') }} as o
    on l.project = o.project and l.created_serial = o.created_serial
left join {{ ref('int_word_risk') }} as w
    on l.project = w.project and l.created_serial = w.created_serial
left join {{ ref('int_lookalikes') }} as k on l.project = k.project
