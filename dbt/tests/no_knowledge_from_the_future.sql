-- The first package of a campaign cannot already have a record. If it does, the score is
-- using something that was not public yet.
select f.project from {{ ref('int_features') }} as f
inner join (
    select l.owner as owner, min(b.known_bad_at) as first_known_at
    from {{ ref('int_launches') }} as l
    inner join {{ ref('int_labels') }} as b
        on l.project = b.project and l.created_serial = b.created_serial
    where b.known_bad_at is not null and l.owner != '' group by l.owner
) as k on f.owner = k.owner
where f.owner_known_bad > 0 and f.created_at <= k.first_known_at
