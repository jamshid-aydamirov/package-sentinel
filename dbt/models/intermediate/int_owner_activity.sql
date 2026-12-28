{{ config(order_by='(project, created_serial)') }}
-- What the uploading account had done before the decision moment.
with first_seen as (
    select username, min(event_at) as first_seen_at
    from {{ ref('stg_events') }} where username != '' group by username
),

all_creations as (
    select e.username as owner, e.project as project, min(e.event_at) as created_at
    from {{ ref('stg_events') }} as e
    inner join (select project, serial from {{ ref('stg_events') }}
                where event_type = 'project_created') as c on e.project = c.project
    where e.event_type = 'owner_added' and e.username != ''
      and e.serial >= c.serial and e.serial <= c.serial + 5
    group by owner, project
),

portfolio as (
    select owner, groupArray(created_at) as created_times from all_creations group by owner
),

known_bad as (
    select l.owner as owner, {{ alias_of('l.owner') }} as alias, assumeNotNull(b.known_bad_at) as at
    from {{ ref('int_launches') }} as l
    inner join {{ ref('int_labels') }} as b
        on l.project = b.project and l.created_serial = b.created_serial
    where l.owner != '' and b.known_bad_at is not null
),

bad_owners as (select owner, groupArray(at) as times from known_bad group by owner),
-- Blocked people often return as name1, name_2, name-003. Compare the letters only.
bad_aliases as (
    select alias, groupArray(at) as times from known_bad where length(alias) >= 5 group by alias
)

select l.project as project, l.created_serial as created_serial,
       if(l.owner = '', null, dateDiff('hour', f.first_seen_at, l.created_at)) as owner_age_hours,
       arrayCount(t -> t < l.created_at, p.created_times) as owner_earlier_projects,
       arrayCount(t -> t > l.decided_at - interval 1 day and t <= l.decided_at, p.created_times) as owner_projects_24h,
       arrayCount(t -> t < l.created_at, q.times) as owner_known_bad,
       arrayCount(t -> t < l.created_at, a.times) as alias_known_bad
from {{ ref('int_launches') }} as l
left join first_seen as f on l.owner = f.username
left join portfolio as p on l.owner = p.owner
left join bad_owners as q on l.owner = q.owner
left join bad_aliases as a on {{ alias_of('l.owner') }} = a.alias
