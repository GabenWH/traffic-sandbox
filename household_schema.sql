CREATE TABLE household_relation (
    id TEXT PRIMARY KEY NOT NULL,
    home_site TEXT NOT NULL REFERENCES gameplay_site(id),
    moving_to TEXT REFERENCES gameplay_site(id),
    CHECK(moving_to IS NULL OR moving_to <> home_site)
) STRICT;
CREATE INDEX household_home ON household_relation(home_site);
CREATE INDEX household_target ON household_relation(moving_to);

CREATE TABLE resident_relation (
    person_id INTEGER PRIMARY KEY CHECK(person_id >= 0),
    household_id TEXT NOT NULL REFERENCES household_relation(id),
    member_order INTEGER NOT NULL CHECK(member_order BETWEEN 0 AND 3),
    arrival_order INTEGER CHECK(arrival_order BETWEEN 0 AND 3),
    workplace TEXT REFERENCES gameplay_site(id),
    worksite TEXT REFERENCES gameplay_site(id),
    UNIQUE(household_id, arrival_order),
    UNIQUE(household_id, member_order)
) STRICT;
CREATE INDEX resident_workplace ON resident_relation(workplace);
CREATE INDEX resident_worksite ON resident_relation(worksite);
