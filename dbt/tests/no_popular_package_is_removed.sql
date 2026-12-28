-- The 1,000 most downloaded packages are all on PyPI. If the log says one is not, we misread the log.
-- This caught Django: its 2010 records have serial numbers out of order.
-- (Further down the list, packages that really were removed still get downloads.)
select project, popularity_rank from {{ ref('dim_project') }}
where is_removed and popularity_rank between 1 and 1000
