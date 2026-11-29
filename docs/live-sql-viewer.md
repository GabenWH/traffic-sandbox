# Inspect the running map on Linux

Start the [live city runner](live-city-linux.md) and wait for its `ready` line. Copy the printed IPC path. In a second terminal, run the following commands from the spike root, substituting that path for `PATH`.

```bash
python live_sql_viewer.py --socket PATH
```

Choose a numbered table, then a row. The row shows its stored fields. Choose **Follow declared relationships** to see incoming and outgoing foreign keys. Choose a linked row to inspect it. The displayed column pairs distinguish multiple relationships to the same table. **Browse all matches** opens the complete paginated set for a relationship with more than two matches. Enter refreshes the current screen, `n` advances a page, `b` goes back and `q` exits.

## Read from scripts

```bash
python live_sql_viewer.py --socket PATH tables
python live_sql_viewer.py --socket PATH count driver_assignment
python live_sql_viewer.py --socket PATH rows driver_assignment --limit 3
python live_sql_viewer.py --socket PATH row event_clock '[1]'
python live_sql_viewer.py --socket PATH links resident_relation '[0]'
python live_sql_viewer.py --socket PATH watch consumed_shift --interval 1 --samples 5 --limit 3
```

Each command prints JSON. For a composite primary key, pass its values in the order shown by `tables`. For all peers of a specific relationship, use `peers TABLE KEY RELATION --offset N --limit N`, copying the relation ID from `links`. Page numbers and row counts can change between requests as gameplay advances. A missing row reports an error. Text properties show the first 512 characters. Binary properties show the byte count.

## Data and access

The runner serves a request between ordinary simulation updates, directly on the active gameplay SQLite connection. The viewer exposes declared gameplay tables with primary keys and the foreign keys between them. An ownership assignment describes a resident and a registered vehicle. The traffic engine tracks active road actors, poses, and lane changes. A map checkpoint is a separate file.

The `--socket` argument names a fresh owner-only directory containing local POSIX named pipes. Both processes must run as the same Linux user. Rows pass through kernel pipe buffers, and the viewer creates a reply pipe for each read. The runner removes its endpoint on a normal shutdown. If a process is killed, start the next session with a fresh endpoint path. Redirected CLI output is retained only if the caller chooses to save it.

The protocol accepts named read operations. A request can show up to 32 rows, or 8 relationship roles with 2 preview rows each. One poll serves at most one query request. SQLite checks its 25 ms query deadline every 1,000 virtual-machine instructions. Transport uses nonblocking I/O on the simulation thread. No refresh runs until a client asks. A client times out after 15 wall seconds without a complete reply.
