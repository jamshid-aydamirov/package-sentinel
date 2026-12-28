-- New buckets need a new scorecard: run "sentinel train".
select distinct arrayJoin(signals) as bucket from {{ ref('int_signals') }}
where bucket not in (select bucket from {{ source('ml', 'scorecard') }})
