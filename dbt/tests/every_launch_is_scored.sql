-- A package that disappears between the first and last model would be a silent miss.
select l.project from {{ ref('int_launches') }} as l
left anti join {{ ref('fct_package_risk') }} as r
    on l.project = r.project and l.created_serial = r.created_serial
