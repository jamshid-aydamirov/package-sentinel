{{ config(order_by='(project, created_serial)') }}
-- Each fact is placed in a named bucket, such as 'account_age:under 1 hour'.
-- The scorecard gives every bucket a fixed number of points.
select project, created_serial, owner, created_at, decided_at, [
    concat('account_age:', multiIf(
        owner = '', 'organisation',
        owner_age_hours < 1, 'under 1 hour',
        owner_age_hours < 24, 'under 1 day',
        owner_age_hours < 168, 'under 1 week',
        owner_age_hours < 720, 'under 1 month',
        owner_age_hours < 8760, 'under 1 year',
        owner_age_hours < 26280, '1 to 3 years', 'over 3 years')),
    concat('packages_in_24h:', multiIf(
        owner = '', 'organisation',
        owner_projects_24h <= 1, '1', owner_projects_24h = 2, '2', owner_projects_24h <= 4, '3 to 4',
        owner_projects_24h <= 9, '5 to 9', owner_projects_24h <= 29, '10 to 29', '30 or more')),
    concat('earlier_packages:', multiIf(
        owner = '', 'organisation',
        owner_earlier_projects = 0, 'none', owner_earlier_projects <= 2, '1 to 2',
        owner_earlier_projects <= 9, '3 to 9', '10 or more')),
    concat('account_record:', multiIf(owner_known_bad > 0, 'had a bad package', 'clean')),
    concat('similar_account:', multiIf(
        owner_known_bad > 0 or alias_known_bad = 0, 'none',
        alias_known_bad = 1, 'one bad package', 'several bad packages')),
    concat('name_theme:', multiIf(
        word_risk < 0.015, 'normal', word_risk < 0.03, 'slightly raised', word_risk < 0.05, 'raised',
        word_risk < 0.1, 'high', 'very high')),
    concat('lookalike:', multiIf(
        imitates = '', 'no', imitates_rank <= 1000, 'of a top 1,000 package', 'of a popular package')),
    concat('files:', multiIf(
        has_binary, 'compiled', has_source and has_wheel, 'source and wheel',
        has_source, 'source only', has_wheel, 'wheel only', 'none')),
    concat('first_version:', multiIf(
        first_version in ('0.1.0', '0.0.1', '1.0.0', '0.1', '1.0', '0.0.0'), first_version,
        first_major between 1990 and 2100 or first_major > 19900000, 'a date',
        first_major >= 9, '9 or higher', 'other')),
    concat('early_releases:', multiIf(early_releases <= 1, '1', early_releases = 2, '2', '3 or more')),
    concat('name_length:', multiIf(
        length(project) <= 5, 'up to 5', length(project) <= 12, '6 to 12',
        length(project) <= 20, '13 to 20', 'over 20')),
    concat('name_words:', multiIf(length(words) = 1, '1', length(words) <= 3, '2 to 3', '4 or more')),
    concat('name_digits:', if(match(project, '[0-9]{2,}'), 'yes', 'no')),
    concat('account_digits:', if(match(owner, '[0-9]{2,}$'), 'yes', 'no')),
    concat('name_history:', if(earlier_registrations > 0, 'used before', 'new'))
] as signals
from {{ ref('int_features') }}
