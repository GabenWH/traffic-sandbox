-- One supply quantity per material and holder. The same id may name a road and a building.
CREATE TABLE supply_resource (
    id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0 AND trim(id) = id)
) STRICT;

CREATE TABLE supply_holder (
    kind TEXT NOT NULL CHECK (kind IN ('building','road','vehicle')),
    id TEXT NOT NULL CHECK (length(id) > 0),
    site_id TEXT REFERENCES gameplay_site(id),
    PRIMARY KEY (kind,id),
    CHECK ((kind = 'building' AND site_id IS NOT NULL AND site_id = id)
        OR (kind != 'building' AND site_id IS NULL))
) STRICT;

CREATE TABLE supply_balance (
    holder_kind TEXT NOT NULL,
    holder_id TEXT NOT NULL,
    resource_id TEXT NOT NULL REFERENCES supply_resource(id),
    amount REAL NOT NULL CHECK (amount >= 0 AND amount <= 1.7976931348623157e308),
    PRIMARY KEY (holder_kind,holder_id,resource_id),
    FOREIGN KEY (holder_kind,holder_id) REFERENCES supply_holder(kind,id) ON DELETE CASCADE
) STRICT;
