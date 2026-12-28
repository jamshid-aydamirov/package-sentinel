{{ config(order_by='project') }}
-- New names that are one typing mistake away from a popular package.
with new_names as (
    select distinct project, {{ squash('project') }} as squashed
    from {{ ref('int_launches') }}
    where project not in (select project from {{ ref('stg_popular') }})
),

popular as (
    select project, rank, squashed from {{ ref('stg_popular') }}
    where rank <= {{ var('popular_rank') }} and length(squashed) >= 5
),

candidates as (
    select distinct n.project as project, n.squashed as squashed, p.project as target,
           p.squashed as target_squashed, p.rank as target_rank
    from (select *, arrayJoin({{ deletions('squashed') }}) as key from new_names) as n
    inner join (select *, arrayJoin({{ deletions('squashed') }}) as key from popular) as p using (key)
)

select project,
       argMin(target, target_rank) as imitates,
       min(target_rank) as imitates_rank,
       min(damerauLevenshteinDistance(squashed, target_squashed)) as distance
from candidates
where damerauLevenshteinDistance(squashed, target_squashed) <= 1
group by project
