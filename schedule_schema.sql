-- One city's default workday. Its times feed the engine's commute calculation.
CREATE TABLE IF NOT EXISTS city_work_schedule (
    schedule_id TEXT PRIMARY KEY CHECK (schedule_id = 'workday'),
    work_start REAL NOT NULL CHECK (work_start >= 0),
    work_end REAL NOT NULL CHECK (work_end > work_start AND work_end < 86400),
    departure_window REAL NOT NULL CHECK (departure_window BETWEEN 0 AND 21600)
);

-- The sequence survives consuming or cancelling every outstanding event.
CREATE TABLE IF NOT EXISTS event_clock (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    sequence INTEGER NOT NULL CHECK (typeof(sequence) = 'integer' AND sequence >= 0)
);

-- Old v1 saves can independently contain a queued event and/or a deduplication key.
-- A pending row with deduplicated=1 is the normal case. A NULL due time is a key-only marker.
CREATE TABLE IF NOT EXISTS scheduled_event (
    event_key TEXT PRIMARY KEY NOT NULL,
    due_time REAL,
    sequence INTEGER,
    kind TEXT,
    payload_json TEXT,
    deduplicated INTEGER NOT NULL CHECK (deduplicated IN (0,1)),
    CHECK (
        (due_time IS NULL AND sequence IS NULL AND kind IS NULL AND payload_json IS NULL AND deduplicated=1)
        OR
        (typeof(due_time) IN ('integer','real') AND typeof(sequence)='integer' AND sequence>=0
         AND typeof(kind)='text' AND typeof(payload_json)='text')
    )
);
CREATE INDEX IF NOT EXISTS scheduled_event_due
    ON scheduled_event(due_time, sequence) WHERE due_time IS NOT NULL;

-- Keep only the latest admitted commute day. An empty pending queue cannot express this history.
CREATE TABLE IF NOT EXISTS consumed_shift (
    person_id INTEGER PRIMARY KEY REFERENCES resident_relation(person_id) ON DELETE CASCADE,
    service_day INTEGER NOT NULL CHECK (typeof(service_day)='integer' AND service_day>=0)
);
