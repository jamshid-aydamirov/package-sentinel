{{ config(order_by='(created_at, project)') }}
-- The product: every new package with its score, its band and the reasons, in plain words.
with scored as (
    select s.project as project, s.created_serial as created_serial,
           sum(c.points) as score,
           arrayStringConcat(arraySlice(arrayMap(x -> x.2, arrayReverseSort(x -> x.1,
               groupArrayIf((c.points, concat(replaceAll(replaceOne(s.bucket, ':', ': '), '_', ' '),
                                              ' (+', toString(c.points), ')')), c.points >= 10))), 1, 4), '; ') as reasons
    from (select project, created_serial, arrayJoin(signals) as bucket
          from {{ ref('int_signals') }}) as s
    inner join {{ source('ml', 'scorecard') }} as c on s.bucket = c.bucket
    group by s.project, s.created_serial
),

limits as (
    select maxIf(min_score, band = 'critical') as critical, maxIf(min_score, band = 'high') as high,
           maxIf(min_score, band = 'elevated') as elevated
    from {{ source('ml', 'bands') }}
)

select f.project as project, f.created_serial as created_serial, f.created_at as created_at,
       f.decided_at as decided_at, f.owner as owner, f.first_version as first_version,
       toInt32(s.score) as score,
       multiIf(s.score >= m.critical, 'critical', s.score >= m.high, 'high',
               s.score >= m.elevated, 'elevated', 'low') as band,
       s.reasons as reasons, f.imitates as imitates,
       b.is_bad as is_bad, b.is_reported_malicious as is_reported_malicious,
       b.is_quarantined as is_quarantined,
       b.known_bad_at as known_bad_at, b.taken_down_at as taken_down_at,
       concat('https://pypi.org/project/', f.project, '/') as url
from {{ ref('int_features') }} as f
inner join scored as s on f.project = s.project and f.created_serial = s.created_serial
inner join {{ ref('int_labels') }} as b on f.project = b.project and f.created_serial = b.created_serial
cross join limits as m
