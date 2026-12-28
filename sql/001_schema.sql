-- Bronze layer: data as received, plus the minimum typing needed to query it.
-- ReplacingMergeTree keeps one row per ORDER BY key, so loading the same data
-- twice is harmless. Query with FINAL when you need exact counts.

CREATE DATABASE IF NOT EXISTS raw;
CREATE DATABASE IF NOT EXISTS ops;

-- Every public action on PyPI in the history window.
CREATE TABLE IF NOT EXISTS raw.pypi_events
(
    serial      UInt64,
    project     String,
    name        String,
    version     String,
    event_at    DateTime('UTC'),
    event_type  LowCardinality(String),
    detail      String,
    loaded_at   DateTime('UTC') DEFAULT now('UTC')
)
ENGINE = ReplacingMergeTree(loaded_at)
PARTITION BY toYear(event_at)
ORDER BY (project, event_at, serial);

-- Which serial ranges have been loaded. Quality checks use it to prove there are no holes.
CREATE TABLE IF NOT EXISTS ops.history_batches
(
    from_serial UInt64,
    to_serial   UInt64,
    rows        UInt32,
    loaded_at   DateTime('UTC') DEFAULT now('UTC')
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY from_serial;

-- One row per release seen live, with the project's details at that moment.
-- PyPI deletes these details when it removes a package; this table keeps them.
-- ReplacingMergeTree keeps the row with the highest version, so first_wins counts
-- down: when a release is captured twice, the earliest sighting is the one kept.
CREATE TABLE IF NOT EXISTS raw.release_snapshots
(
    project            String,
    name               String,
    version            String,
    uploaded_at        DateTime64(3, 'UTC'),
    observed_at        DateTime64(3, 'UTC'),
    source             LowCardinality(String),
    summary            String,
    description_length UInt32,
    author_domain      String,
    has_homepage       Bool,
    project_urls       Map(String, String),
    dependencies       Array(String),
    owners             Array(String),
    maintainers        Array(String),
    organization       String,
    release_count      UInt32,
    first_release_at   DateTime64(3, 'UTC'),
    previous_release_at Nullable(DateTime64(3, 'UTC')),
    file_count         UInt16,
    total_bytes        UInt64,
    has_sdist          Bool,
    has_wheel          Bool,
    file_sha256        Array(String),
    last_serial        UInt64,
    ingested_at        DateTime64(3, 'UTC') DEFAULT now64(3, 'UTC'),
    first_wins         UInt64 MATERIALIZED 10000000000000 - toUnixTimestamp64Milli(observed_at)
)
ENGINE = ReplacingMergeTree(first_wins)
PARTITION BY toYYYYMM(uploaded_at)
ORDER BY (project, version);

-- Projects that PyPI quarantined or that vanished while we were watching.
CREATE TABLE IF NOT EXISTS raw.project_status
(
    project     String,
    status      LowCardinality(String),
    observed_at DateTime64(3, 'UTC'),
    last_serial UInt64,
    ingested_at DateTime64(3, 'UTC') DEFAULT now64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(ingested_at)
ORDER BY (project, status, last_serial);

-- Confirmed malicious packages from the OpenSSF database.
CREATE TABLE IF NOT EXISTS raw.malicious_packages
(
    project      String,
    osv_id       String,
    published_at DateTime('UTC'),
    modified_at  DateTime('UTC'),
    all_versions Bool,
    versions     Array(String),
    sources      Array(String),
    summary      String,
    loaded_at    DateTime('UTC') DEFAULT now('UTC')
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (project, osv_id);

-- Most-downloaded packages: the names worth imitating.
CREATE TABLE IF NOT EXISTS raw.popular_packages
(
    snapshot_date Date,
    rank          UInt32,
    project       String,
    downloads_30d UInt64,
    loaded_at     DateTime('UTC') DEFAULT now('UTC')
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (snapshot_date, project);

CREATE TABLE IF NOT EXISTS ops.quality_results
(
    run_at      DateTime('UTC'),
    check_name  LowCardinality(String),
    passed      Bool,
    observed    Float64,
    expectation String
)
ENGINE = MergeTree
ORDER BY (check_name, run_at);
