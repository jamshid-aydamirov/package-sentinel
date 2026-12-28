{{ config(order_by='(month, band)') }}
-- How well the score did on packages it had never seen, month by month.
select w.trained_until as month, w.band as band,
       count() as packages, sum(b.is_bad) as bad_packages,
       sum(b.is_reported_malicious) as reported_malicious,
       uniqExact(f.owner) as accounts, uniqExactIf(f.owner, b.is_bad) as bad_accounts,
       quantileExactIf(0.5)(dateDiff('minute', f.decided_at, b.known_bad_at) / 60,
                            b.is_bad and b.known_bad_at > f.decided_at) as median_hours_earlier
from {{ source('ml', 'walk_forward') }} as w
inner join {{ ref('int_labels') }} as b
    on w.project = b.project and w.created_serial = b.created_serial
inner join {{ ref('int_features') }} as f
    on w.project = f.project and w.created_serial = f.created_serial
group by month, band
