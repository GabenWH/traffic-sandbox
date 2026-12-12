# Lane Simulator

An interactive city and traffic simulator. One C++ Panda3D scene supplies both
the top-down 2D map and freely rotating 3D roads and overpasses. Python retains
editing, gameplay orchestration and Tk panels. The current
city-builder foundation supports authored polyline roads with generated lane
children and versioned JSON world saves. The older fixed freeway merge remains
in the traffic engine while its behavior is migrated onto constructed roads;
it is no longer the world-save format.

## Run on Linux

From the repository root, create a virtual environment. This keeps pip out of
the system Python, which Arch and other distributions protect.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Open the SQL-backed New York City visual map with `python3 nyc_city_preview.py` or
`python3 freeway_simulator.py --scenario nyc-parcels`. It includes five neighborhood
views, the East River waterfront and mapped subway entrances. See the
[gallery controls, data sources and native setup](docs/NYC_VISUAL_MAP.md).

Start with the Tk map to run without the Panda3D C++ SDK:

```bash
.venv/bin/python freeway_simulator.py --viewer tk
```

The default Panda3D viewer needs C++ headers that match the Panda3D wheel,
including its Eigen setting. Follow the [native viewer setup](native/viewer/README.md#setup)
before launching it. A local C++17 compiler is required for constructed-road
traffic with either viewer; see [native engine usage and parity tests](native/traffic/README.md).
See [numeric runtime storage](docs/NUMPY_LAYOUT.md) and [shared walking trees](docs/SHARED_WALKING.md)
for buffer ownership and routing costs.

Launch Manhattan with employed residents, run their mode-choice benchmark, or replay the MTA station-demand data.

```bash
.venv/bin/python freeway_simulator.py --scenario manhattan --viewer tk
.venv/bin/python tools/manhattan_commutes.py --households 2048 --seed 42
.venv/bin/python tools/run_rail_replay.py
```

The first launch compiles the bundled MTA schedules and Census streets. Subsequent launches reuse the SQLite map. For other networks, see [rail map imports](docs/TRANSIT.md#passenger-rail) and the [Manhattan data and assumptions](benchmarks/manhattan/README.md).

Click **3D roads** to switch the shared scene to perspective. Alt+middle-drag
orbits; middle-drag pans, the wheel zooms toward the pointer, and right-click
opens the context menu in both modes. Choose **Build road** and click
vertices. Page Up and Page Down raise or lower the next vertex by 10 feet;
Enter finishes the road and Escape cancels it. Clicking an existing elevated
road end starts at that end's height. Crossings at different heights remain
separate for routing. Road elevations and the 3D camera are saved with the
world. Construction and inspection retain the shared editor controls. See
[shared viewer behavior](docs/NATIVE_VIEWER.md). Use `--viewer tk` explicitly for
the legacy Tk map.

Use the **Units** menu to switch between Imperial (mph/feet) and Metric
(km/h/metres). Change `DEFAULT_UNIT_SYSTEM` in `config.py` to select the default
for new windows. The model keeps one pixel as one foot of roadway. The existing
Simulation and traffic-Inspector controls still target the older traffic engine;
connecting that engine to constructed-road routes and intersection controls is
the next integration milestone. Geometric crossings already split roads into
explicit, persistent intersection objects. Intersections generate directed
lane-to-lane movements, and the city compiles those movements into a layered
mobility graph searched by a transport-agnostic A* implementation. See
[`docs/ROUTING.md`](docs/ROUTING.md) for the routing model and extension points.

The city builder starts on a 5,000 × 3,500 grassy terrain map with deterministic
trees. The **Build** dropdown opens a JSON-backed Buildables catalog for road
and building templates. Roads use click-to-place polyline vertices with Enter
to finish; buildings use one-click footprint placement. Edit
[`ui_tools/buildables.json`](ui_tools/buildables.json) to add templates, and see
[`docs/BUILDABLES.md`](docs/BUILDABLES.md) for the schema. Use the middle mouse
button to pan, the mouse wheel to zoom toward the cursor, and **Reset view** to
return to the starting view.

Use **Test route** to click a starting and destination lane on constructed
roads. It draws the shortest directed A* route, highlighting lane travel and
intersection movements, from the exact clicked positions without requiring cars
or building demand yet. Intersections have real lane setbacks, and every
single-road two-way endpoint derives a visible cul-de-sac with turnaround
routing. If another road joins that endpoint, it becomes a standard multi-road
intersection. One-way roads keep ordinary terminal endpoints. Clicking an
intersection or cul-de-sac in the route tester uses that whole junction rather
than guessing a nearby lane.

Use **Test traffic** to toggle intersections and cul-de-sacs as temporary
combined sources and sinks. Once at least two are enabled, each periodically
spawns a lightweight car routed to another enabled junction. Cyan/red rings
mark active endpoints; click one again to disable it, and press Escape to clear
the test traffic setup. These endpoints and cars are intentionally not saved.
Routed test cars now own an inspectable behavior brain: they accelerate and
brake, queue behind cars sharing the same current lane even when their later
turns differ, and obey authored all-way stops. A linear-time longitudinal
occupancy grid supplies nearby-car observations and prevents overlapping
movement or spawning onto an occupied lane.
Select a standard intersection with **Inspect** and set **All-way stop** to
`yes`; white stop bars show the controlled approaches. Cars decide when to
request entry after a complete stop, while a runtime coordinator records
arrival order and prevents conflicting claims. Equal arrivals use deterministic
clockwise approach order. Select a routed car to inspect its brain state and
wait reason. Standard intersections also support fixed-time signal plans with
green, yellow, and all-red intervals, scheduled plan changes after clearance,
and fail-closed behavior when a controller is missing. A car already inside a
signalized crossing keeps moving until its body clears; red signals are never
overridden by deadlock recovery. Routed cars automatically use perfectly compliant turn signals:
left/right indicators activate 100 feet before a turn, U-turns signal left,
and the signal remains active until the car clears the movement.

**Roundabouts and uncontrolled intersections:** use the intersection Inspector's
**Junction type** field (`standard` or `roundabout`). Uncontrolled intersections
now yield to conflicting traffic and check for space beyond the junction.
The Inspector's **Routing check** reports missing lane or walking connections,
broken roundabout routes, and missing or conflicting green phases in generated
signal plans. The check runs when a junction is created, loaded, or changed.
Single-lane roundabouts use shared circular lane sections, yield-controlled
entrances, a 12 mph circulating speed and exit signals. Each car's Inspector has
an editable **Merge style** (`rolling` or `cautious`) and shows its **Phantom target**.
Rolling drivers adjust speed into gaps; cautious drivers wait for larger openings.
Changing type clears
temporary cars so their routes can be regenerated. See
[`docs/JUNCTIONS.md`](docs/JUNCTIONS.md) for testing instructions and a plain-English
walkthrough of the reusable merge logic.

Roads and buildings also share persistent lifecycle, local inventory,
condition, and active-work state as groundwork for worker-and-resource-driven
construction and maintenance. This state is not yet used to gate routing or
building operation.

**Save** writes the generic city world, including terrain, roads and derived
road-port movement controls, parcels/buildings, display units, and camera state.
**Load** accepts
that versioned world format and reconstructs derived lane geometry. Traffic
runtime and canvas item IDs are intentionally not persisted.

Use the **File** and **Simulation** dropdown tools just as before. **Inspect** opens its panel in the bottom-left corner of the main canvas; while it is active, left-click a car, speed-limit sign, or lane to inspect and edit supported fields, or click empty space for global stats. Fields use sliders, validated text input, or read-only labels. The toolbar order and enabled tools are editable in [`ui_tools/toolbar.json`](ui_tools/toolbar.json); each tool has its own module in `ui_tools/tools/`. Starting the app automatically runs `ui_tools.sync_toolbar`, which appends newly discovered tools without changing existing order or enabled settings. See [`docs/TOOLS.md`](docs/TOOLS.md) for the full tool workflow.

Requires Python with tkinter (included by default with most desktop Python installations).
The default map and perspective viewer require Panda3D and its matching C++ SDK;
the explicit `--viewer tk` map can run without the viewer SDK.

Run the model and persistence tests with:

```bash
python3 -m unittest discover -s tests -v
```

Historical Python engines are retained only as differential-test references.
To compare those frozen references on the mixed 240-car stress network:

```bash
python3 tools/compare_traffic_engines.py dense-network-gauntlet \
  --seeds 7 --seconds 60 --repeats 2 --window-seconds 10
```

The report includes per-window completions, mean/peak active cars, overlaps,
hard-gridlock time, and p99 tick cost so flow degradation is visible over time.
For an intentionally long soak, increase `--seconds` to `600` or `1800`; dense
paired runs can take substantially longer than simulated time.
Use `--repeats 1` only for scouting: a single ordered pair cannot evaluate
determinism or eliminate engine-order bias from its performance gate.

## City gameplay

Placed homes and service buildings can participate in the persistent town simulation. See [the gameplay guide](docs/GAMEPLAY.md) for construction, household invitations, food supply, worker assignments, bus lines, saving and housing desirability. Run `python tools/run_city_gameplay.py` for the authored-city integration scenario.
