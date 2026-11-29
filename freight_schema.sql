CREATE TABLE freight_job (
    truck_id TEXT PRIMARY KEY NOT NULL,
    holder_kind TEXT NOT NULL DEFAULT 'vehicle' CHECK (holder_kind = 'vehicle'),
    source TEXT NOT NULL REFERENCES gameplay_site(id),
    destination TEXT NOT NULL REFERENCES gameplay_site(id),
    resource TEXT NOT NULL REFERENCES supply_resource(id),
    amount REAL NOT NULL CHECK (typeof(amount) IN ('integer','real') AND amount > 0 AND amount <= 1.7976931348623157e308),
    stage TEXT NOT NULL CHECK (stage IN ('to_source','loading','outbound','unloading','return')),
    FOREIGN KEY (holder_kind,truck_id) REFERENCES supply_holder(kind,id)
);
CREATE INDEX freight_incoming ON freight_job(destination,resource);
