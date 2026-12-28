{{ config(order_by='(project, created_serial)') }}
-- What we later learned about each package. Used to train and to grade, never to score.
with reported as (
    -- A report belongs to the registration that was live when it was published.
    select l.project, max(l.created_serial) as created_serial, any(m.reported_at) as reported_at
    from {{ ref('int_launches') }} as l
    inner join {{ ref('stg_malicious') }} as m on l.project = m.project
    where l.created_at <= m.reported_at + interval 1 day
    group by l.project
)

select l.project as project, l.created_serial as created_serial,
       r.created_serial > 0 as is_reported_malicious,
       l.is_quarantined as is_quarantined,
       is_reported_malicious or l.is_quarantined as is_bad,
       if(is_bad, least(coalesce(l.quarantined_at, l.removed_at), coalesce(l.removed_at, l.quarantined_at)),
          null) as taken_down_at,
       -- The first moment anybody could have known: a quarantine or a public report.
       multiIf(is_reported_malicious and l.is_quarantined,
                   least(greatest(r.reported_at, l.created_at), assumeNotNull(l.quarantined_at)),
               is_reported_malicious, greatest(r.reported_at, l.created_at),
               l.is_quarantined, assumeNotNull(l.quarantined_at),
               null) as known_bad_at
from {{ ref('int_launches') }} as l
left join reported as r on l.project = r.project and l.created_serial = r.created_serial
