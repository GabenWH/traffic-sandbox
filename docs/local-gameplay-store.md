# Local gameplay store prototype

This branch starts at `70a8667e04141d4987829d7ba47d0871be956a5b`. Start the simulator as usual. Creating a `CitySimulation` opens one in-memory SQLite connection for that map and installs the adjacent SQL schemas. Commands use that connection during play. The standalone town/testbed scenarios keep their existing paths except where they also use the transit rider model. The prototype uses SQLite 3.37 or later for STRICT tables.

## Reproduced on the original Python runtime

| Experiment | Original observation | Prototype behavior |
| --- | --- | --- |
| Change one resident’s address while the household stays put | Two live answers for the same address, followed by save/load rejection | The resident reads the household address through ordered membership. A move changes the shared address once. |
| Import a resident with a nonexistent workplace or temporary site | The city accepted a broken reference | The assignment must refer to a registered map site. A worker’s permanent employer and temporary worksite remain distinct. |
| Change a worker’s employer before the shift | The old employer’s leave and return times stayed queued under the same person/day keys | A pre-departure reassignment recalculates pending shift events. |
| Import a bus roster with an unknown rider, or change only one side of the riding relationship | Contradictory passenger and bus records loaded | One ordered ride row answers both queries. The importer reconciles both legacy projections and rejects invalid rosters or queues. |
| Restore two residents assigned the same car, or restore a driver who is missing | Both copies could survive loading | A unique driver assignment references one resident and one vehicle. |
| Reserve a delivery against a missing truck or use a negative reservation | The city accepted the job | A job links to a registered truck, source, destination and material. The stage determines whether the amount is reserved or loaded. |
| Reject the credit after debiting a material transfer | Stock could disappear | SQL-backed transfers and freight handoffs roll back their changes together. |
| Keep a world snapshot and continue running the buses | A previously captured bus roster changed | Saved data contains detached values. |
| Interrupt a desktop write after the destination was opened | The prior map was truncated | The desktop writes and flushes a same-directory temporary file before replacement. A crash can leave a temporary file. |

The original runtime already kept movement in native C++ and used NumPy for resident columns. “Stored in Python” described several logical records, not the whole simulation.

The pinned suite already exercised relocation in progress, active bus passengers and waiting queues, invalid household membership, double-booked parking and partial construction deliveries. Those are meaningful save tests. A valid round trip alone could still leave two writers for a fact between saves. The new regressions exercise commands on a running map, reject a bad command or checkpoint, then continue the same map to check its outcome. See the [original city save tests](https://github.com/GabenWH/traffic-sandbox/blob/70a8667e04141d4987829d7ba47d0871be956a5b/tests/test_city_gameplay.py#L175-L218), [parking tests](https://github.com/GabenWH/traffic-sandbox/blob/70a8667e04141d4987829d7ba47d0871be956a5b/tests/test_parking_persistence.py#L17-L86) and [construction tests](https://github.com/GabenWH/traffic-sandbox/blob/70a8667e04141d4987829d7ba47d0871be956a5b/tests/test_construction_persistence.py#L50-L114).

A second pass exercised ownership boundaries. Changing drivers while a relocation or walk to a parked car is active now rejects the command and the original driver completes the trip. A failed transit restore leaves the previous native engine, actors and riders operational. A waiting commuter changes employer without losing today's departure. A live building, road, bus or fleet vehicle cannot be installed into a second map through the tested entry points. The Python adapters check identifier types before binding values, because SQLite can coerce text and numbers even in a STRICT table.

## Where to inspect the live data

| Relationship | Declarative definition | Runtime boundary |
| --- | --- | --- |
| Site identity, households, members, relocation, permanent and temporary employment | `gameplay_schema.sql`, `household_schema.sql` | Geometry and the physical building stay in the map. A retained job can outlive a reduction in that building’s capacity. New assignments use engine eligibility and capacity checks. |
| Driver and assigned vehicle | `driver_schema.sql` | The logical vehicle can exist without a motion actor. |
| Stock held by buildings, roads and vehicles | `supply_schema.sql` | Material IDs and finite quantities are stored. Recipes, payload rules and resource accounting decisions run in the engine. |
| Freight orders and reservations | `freight_schema.sql` | Queues and bay timing remain in the engine. Imports check them against job identity and stage. |
| Workday times, pending events and deduplication | `schedule_schema.sql` | Engine code chooses actions and computes departures. Legacy event-only and marker-only states are representable. |
| Passenger riding a bus, in boarding order | `riding_schema.sql` | Service planning, pedestrian movement, FIFO boarding queues and native bus motion remain separate. |

For an active city, `city.relationship_store.connection` exposes the actual local database. These inspection queries run against the same records gameplay uses.

```sql
SELECT r.person_id, h.home_site, r.workplace, r.worksite
FROM resident_relation AS r
JOIN household_relation AS h ON h.id = r.household_id
ORDER BY h.id, r.member_order;

SELECT holder_kind, holder_id, resource_id, amount
FROM supply_balance ORDER BY holder_kind, holder_id, resource_id;

SELECT truck_id, source, destination, resource, amount, stage
FROM freight_job ORDER BY truck_id;

PRAGMA foreign_key_check;
```

Use simulator commands for changes that require game rules. Foreign keys and uniqueness protect structure. They do not choose employers, count beds under relocation policy, determine treatment or calculate routing. No gameplay behavior runs in SQL triggers.

## What SQLite eliminates and what it costs

| Fact or operation | Prototype SQLite implementation | Equivalent typed in-memory implementation |
| --- | --- | --- |
| Resident's home and household members | A resident row points to one household. The join above gives the address. The unique household/order pair preserves membership order. | Store household ID on each resident, maintain an ordered members index or scan for every list, and validate both during moves and imports. The pinned engine wrote an address to every member and rebuilt a person-to-household dictionary on load. Those writes and that dictionary are gone in the coverage slice. |
| Who drives this vehicle? Who has this resident's car? | One row with a resident primary key and unique vehicle key. Lookup in either direction reads that row. | Use two maps and implement transactional insertion, reassignment, deletion, collision checks and restore. The engine still decides when a driver may be changed. |
| Who is on board and in what order? | The rider primary key and unique bus/boarding-order pair protect one current position. A query ordered by boarding order yields the roster. | Keep a per-rider map and ordered per-bus index in sync, or scan riders per bus and sort. The two legacy fields survive as JSON projections. |
| Incoming freight and stock custody | An indexed sum of open job quantities gives incoming supply. A reservation is derived from the job stage. Stock debits, credits and job-stage writes share a transaction. | Maintain a per-destination/material index for fast incoming lookups or scan jobs. Implement rollback or stage writes on a copy. Both designs need engine code to choose when to load or unload. |
| Local save and restore | A single connection owns the prototype tables. The public save still writes the complete v10 JSON map from SQL, Python and the traffic engine. | A typed store also needs to encode its records, rebuild indexes and validate references on load. The SQL prototype **retains** JSON mapping and validation for existing maps. SQLite's backup API alone cannot save the whole simulation. |

Concrete columns and constraints are easier to inspect from a second language. Counting runtime Python only, this branch adds 2,050 lines and removes 215. It also adds 117 lines of SQL. The counts exclude tests, benchmarks, analysis tools and documentation. The adapters and legacy codecs add more source than they remove overall. Promoting SQLite requires a workload where the simpler relationships justify that cost. Keep policies such as job eligibility, shift timing, parking admission and recipes in engine commands. Never use source-table writes alone for a command that also changes engine state.

## Save compatibility and verification

The working database is private to the running map. Save still exports the versioned JSON map, including the native motion checkpoint; Load validates and rebuilds a fresh runtime. The importer rejects the tested contradictory memberships, assignments, rosters, freight custody and schedules before activating the replacement map. This lets existing tools and the local explorer read new saves. This prototype still pays the cost of the compatibility codec.

```sh
python3 -m unittest discover -s tests -v
python3 benchmarks/gameplay_store_parity.py /path/to/unchanged-70a8667 --households 24 --repeats 3
```

The comparison builds the same map in separate processes, advances a shift and an economy, saves, reloads and compares logical outcomes. Its phase durations cover a synthetic workload and are not frame-rate measurements.

Two comparison runs on the bundled Arcata map used 1,024 residents, 512 workers, 100 cars, 4,500 buildings and 1,141 road segments. Across 10,800 ticks per run, both checkouts produced 502 departures, 71 worker arrivals, 19 cars driving at the end and zero resource-balance error. Mean tick cost was 0.97–1.00 ms on the pinned code and 1.17–1.23 ms on the prototype. The largest single ticks were 646–669 ms and 745–746 ms respectively. Other test processes shared the machine. Four final fields differed slightly in each pairing, covering fuel and wait duration. The same four fields also differed on a repeat of the original engine. These runs establish comparable logical outcomes and expose a performance cost. They cannot establish exact replay or production frame times.

The private handoff includes a four-person example captured at one simulation tick as both a JSON map and an SQLite copy. The 15 runtime tables were compared with the same tables reconstructed from that JSON save. The map contains an active relocation, two bus riders, a driver, grain and a freight job. The SQLite copy is for local inspection. The JSON includes the rest of the simulation and can resume gameplay.

## Remaining boundaries

Parking claims and journeys, attendance state, shopping and care visits, household travelling supplies and the native actor checkpoint still have engine-owned data. The SQL site registry provides identity; it does not replace all building attributes. Map editing and capacity reductions can produce retained references that need explicit future lifecycle policy. The compatibility layer adds Python code even as it removes individual duplicate relationships. Retaining this as a prototype preserves the original engine while those boundaries are tested.

A Unity consumer needs the same SQLite feature set, ID conventions, tick boundaries and engine command semantics. This pin contains no tracked C# runtime or Unity scene. Cross-runtime parity remains unverified. A Unity test should load the same map, run identical move, assignment and freight commands, then compare the committed facts and next scheduled events at the same tick.
