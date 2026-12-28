{{ config(order_by='(project, created_serial)') }}
-- Attackers reuse themes. For each word in a new name, how often did accounts using that
-- word in the previous 90 days turn out bad? Only what was public the day before counts.
with words as (
    select l.project as project, l.created_serial as created_serial, l.owner as owner,
           toDate(l.created_at) as day, toDate(b.known_bad_at) as bad_day,
           arrayJoin(arrayDistinct(arrayFilter(w -> length(w) > 2, splitByChar('-', l.project)))) as word
    from {{ ref('int_launches') }} as l
    inner join {{ ref('int_labels') }} as b
        on l.project = b.project and l.created_serial = b.created_serial
),

daily as (
    select word, day, sum(used) as used, sum(bad) as bad from (
        select word, day, uniqExact(owner) as used, 0 as bad from words group by word, day
        union all
        select word, assumeNotNull(bad_day), 0, uniqExact(owner) from words
        where bad_day is not null group by word, bad_day
    ) group by word, day
),

-- Running totals over 90 days, up to and including each day on which something happened.
rolling as (
    select word, day,
           sum(used) over last_90 as used_90, sum(bad) over last_90 as bad_90
    from daily
    window last_90 as (partition by word order by toUInt32(day) range between 90 preceding and 1 preceding)
)

select w.project as project, w.created_serial as created_serial,
       -- Smoothed towards the usual 1% so that one bad case does not condemn a word.
       max((r.bad_90 + 0.2) / (r.used_90 + r.bad_90 + 20)) as word_risk
from words as w
inner join rolling as r on w.word = r.word and w.day = r.day
group by w.project, w.created_serial
