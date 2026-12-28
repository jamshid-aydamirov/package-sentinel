{{ config(order_by='first_seen') }}
-- Bad packages that came from the same account, or from accounts with the same letters.
select if(length({{ alias_of('l.owner') }}) >= 5, {{ alias_of('l.owner') }}, l.owner) as campaign,
       uniqExact(l.owner) as accounts, count() as packages,
       min(l.created_at) as first_seen, max(l.created_at) as last_seen,
       quantileExact(0.5)(dateDiff('minute', l.first_release_at, b.taken_down_at) / 60) as median_hours_online,
       arrayStringConcat(arraySlice(groupArray(l.project), 1, 5), ', ') as examples
from {{ ref('int_launches') }} as l
inner join {{ ref('int_labels') }} as b
    on l.project = b.project and l.created_serial = b.created_serial
where b.is_bad and l.owner != ''
group by campaign having packages >= 5
