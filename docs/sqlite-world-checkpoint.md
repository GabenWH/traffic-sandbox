# Play and inspect a local SQLite world

The experimental branch opens playable SQLite checkpoints and older JSON worlds from the game's File menu. File → Save selects SQLite by default. A filename ending in `.json` uses the original JSON writer. A closed SQLite checkpoint is one file. The old 15-table relationship snapshot lacks the map and engine state required to play.

## Graphical play

Start a generated scenario, or launch directly into one of the supplied playable worlds. Use one of the commands below. The camera in a generated scenario starts near the first scheduled commuter. Gameplay runs immediately. The Tk map and existing Panda desktop share the same gameplay and native road engine.

```bash
python freeway_simulator.py --viewer tk --scenario arcata --inspect-sql /tmp/annie-traffic-live
python freeway_simulator.py --viewer tk --scenario owned --inspect-sql /tmp/annie-traffic-live
python freeway_simulator.py --viewer tk --open-map /absolute/path/to/Mid-delivery.sqlite3 --inspect-sql /tmp/annie-traffic-live
```

Start the read-only SQL inspector in a second terminal.

```bash
python live_sql_viewer.py --socket /tmp/annie-traffic-live
```

Choose a numbered table, row and foreign key to follow. Enter refreshes the result. The private named-pipe endpoint follows the current map when the desktop opens a new world. The inspector reads the simulation's live, map-local relationship database. It can inspect registered cars, their drivers and their material balances. Native motion stays in the C++ engine. [Viewer controls](live-sql-viewer.md)

## Headless play

Run one of the following in the first terminal. The second-terminal command is the same.

```bash
python tools/run_live_city.py arcata --socket /tmp/annie-traffic-live --speed 8
python tools/run_live_city.py owned --socket /tmp/annie-traffic-live --speed 8
python tools/run_live_city.py --load-map /absolute/path/to/world.sqlite3 --socket /tmp/annie-traffic-live --speed 8
```

The connected town starts with 16,000 households and 16,000 owned cars. Stock Arcata houses 16,000 workers and has enough legal home parking for 8,065 owned cars. Normal gameplay scheduling sets the actual number moving at any instant. [Linux scenarios and prerequisites](live-city-linux.md)

## File format

The checkpoint uses 114 tables, including the original prototype's 15 relationship tables. It persists canonical relationship keys and finite balances. The game reconstructs v10 Python data structures to reuse its established world loader. Geometry vectors, selected native motion fragments, event arguments and open-ended properties have individual encoded fields. The conversion inventory names each one. [Source and encoding inventory](sqlite-checkpoint-conversion.md)

The additional SQLite construction section distinguishes a pending shipment, a truck in motion, and a delivered load awaiting credit. The desktop's standard regional provider is supported. Custom finite providers require their own reservation and release contract. Existing runtime behavior at `26ac9b77` includes gameplay reads from in-memory SQLite. Saving adds zero checkpoint queries to normal frames and ticks.

Before replacing a save, the writer constructs a temporary database in the destination directory, validates its schema, identities and foreign keys, decodes it and compares the result to the captured state. It commits and syncs the completed file before atomic replacement. Directory-entry durability after loss of power depends on the filesystem. Open validates a candidate runtime before retiring the active game.

## Reproduce verification

```bash
python -m unittest discover -s tests
python tools/verify_sqlite_checkpoint.py --scenario coupled --runs 5 --output /tmp/traffic-checkpoints
python tools/verify_sqlite_checkpoint.py --scenario arcata --population 64 --runs 3 --output /tmp/traffic-checkpoints
python tools/verify_sqlite_checkpoint.py --scenario coupled --profile-existing 4800 --output /tmp/traffic-checkpoints
python tools/verify_sqlite_checkpoint.py --scenario arcata --profile-existing 1200 --output /tmp/traffic-checkpoints
```

Each I/O comparison saves the same frozen state to JSON and SQLite through the desktop file actions and opens each in a fresh native runtime. Timing includes snapshot capture and publication on Save and runtime preparation on Open. Renderer frame time and simulation tick time are separate measurements. The phase profiles use reopened copies of the same files and time the actual SQLite driver on the simulation thread.
