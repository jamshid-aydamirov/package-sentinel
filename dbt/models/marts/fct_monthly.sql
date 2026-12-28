{{ config(order_by='month') }}
select toStartOfMonth(l.created_at) as month,
       count() as new_packages, uniqExact(l.owner) as accounts,
       sum(b.is_bad) as bad_packages, uniqExactIf(l.owner, b.is_bad) as bad_accounts,
       sum(b.is_reported_malicious) as reported_malicious, sum(b.is_quarantined) as quarantined,
       quantileExactIf(0.5)(dateDiff('minute', l.first_release_at, b.taken_down_at) / 60,
                            b.taken_down_at is not null) as median_hours_online,
       round(100 * countIf(dateDiff('hour', l.first_release_at, b.taken_down_at) >= 24)
             / countIf(b.taken_down_at is not null), 1) as pct_online_over_a_day
from {{ ref('int_launches') }} as l
inner join {{ ref('int_labels') }} as b
    on l.project = b.project and l.created_serial = b.created_serial
group by month
