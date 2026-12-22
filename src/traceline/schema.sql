-- Landing area owned by the ingest step. dbt only reads from these schemas.
create schema if not exists ref;
create schema if not exists raw;
create schema if not exists ops;

create table if not exists ref.products (
    model text primary key,
    description text not null
);

create table if not exists ref.stations (
    station_id text primary key,
    line text not null
);

create table if not exists ref.tests (
    test_name text primary key,
    unit text not null,
    lower_limit numeric not null,
    upper_limit numeric not null,
    plausible_min numeric not null,
    plausible_max numeric not null,
    component text,               -- the part this test exercises, if there is a single one
    check (lower_limit < upper_limit)
);

create table if not exists raw.units (
    serial_number text primary key,
    model text not null,
    line text not null,
    started_at timestamptz not null,
    completed_at timestamptz not null,
    source_file text not null
);

create table if not exists raw.component_usage (
    serial_number text not null,
    component text not null,
    lot_number text not null,
    source_file text not null,
    primary key (serial_number, component)
);

create table if not exists raw.test_results (
    test_id text primary key,
    serial_number text not null,
    test_name text not null,
    station_id text not null,
    attempt int not null,
    measured_value numeric not null,
    tested_at timestamptz not null,
    source_file text not null,
    unique (serial_number, test_name, attempt)
);

create table if not exists raw.machine_events (
    event_id text primary key,
    station_id text not null,
    reason text not null,
    started_at timestamptz not null,
    ended_at timestamptz not null,
    source_file text not null
);

create index if not exists units_file on raw.units (source_file);
create index if not exists component_usage_file on raw.component_usage (source_file);
create index if not exists test_results_file on raw.test_results (source_file);
create index if not exists machine_events_file on raw.machine_events (source_file);

-- One row per file. The check makes "every row is accounted for" a database rule.
create table if not exists ops.ingested_files (
    source_file text primary key,
    dataset text not null,
    sha256 text not null,
    rows_read int not null,
    rows_loaded int not null,
    rows_rejected int not null,
    loaded_at timestamptz not null default now(),
    check (rows_read = rows_loaded + rows_rejected)
);

create table if not exists ops.rejected_rows (
    source_file text not null,
    row_number int not null,      -- 1 = first row after the header
    dataset text not null,
    reasons text[] not null,
    payload jsonb not null,       -- the row exactly as it arrived
    rejected_at timestamptz not null default now(),
    primary key (source_file, row_number)
);

create table if not exists ops.pipeline_runs (
    run_id bigint generated always as identity primary key,
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    status text not null default 'running' check (status in ('running', 'success', 'failed')),
    files_loaded int,
    files_skipped int,
    files_failed int,
    error text
);
