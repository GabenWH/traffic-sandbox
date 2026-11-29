-- Each running map has its own store; IDs are local to that map.
CREATE TABLE gameplay_site (
    id TEXT PRIMARY KEY NOT NULL CHECK(length(id) > 0)
);
