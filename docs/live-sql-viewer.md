# Inspect the running map on Linux

## Open a rendered game

Run these commands from the checkout containing `freeway_simulator.py`, in a terminal on your graphical Linux desktop. To open a saved world in the 2D Tk map, substitute the path to your downloaded checkpoint.

```bash
python freeway_simulator.py --viewer tk --open-map "/path/to/Connected-16000-owned-cars.sqlite3"
```

To start a freshly generated workday, choose one scenario. Each defaults to 16,000 households. The `owned` town provides one car per household. Arcata assigns cars where legal home parking is available. For a smaller preview, append `--households 256`.

```bash
python freeway_simulator.py --viewer tk --scenario owned
python freeway_simulator.py --viewer tk --scenario arcata
```

The default renderer is **Panda3D**, with a native map view and a **3D roads** button. To use it, omit `--viewer tk` from any command above. Install the project requirements and the matching Panda3D C++ SDK development headers first. The project documents its tested SDK/runtime version and Eigen requirements. [Native renderer setup](../native/viewer/README.md)

Gameplay starts running at 1×. Generated scenarios center the camera on the first scheduled worker’s home and print the simulated time until the first departure. A loaded checkpoint restores its saved camera. Use middle-drag to pan and the mouse wheel to zoom. **Simulation → Pause / resume** toggles the clock. **Inspect** with no selected object opens **Simulation stats**, including the speed slider (0.25×–3×). To open another checkpoint while the game is running, choose **File → Load…**.

## Inspect the rendered world

Add `--inspect-sql` with a fresh local path to the game command. In a second terminal from the same checkout, connect to that path.

```bash
python freeway_simulator.py --viewer tk --scenario owned --inspect-sql /tmp/annie-traffic-live
```

```bash
python live_sql_viewer.py --socket /tmp/annie-traffic-live
```

The terminal follows the active map after File Load or New. A failed Load keeps the previous map available. The graphical simulator checks for one request every 100 ms while its Tk event loop is responsive, including while gameplay is paused. Closing the simulator closes the endpoint.

For a headless simulation, start the [live city runner](live-city-linux.md) and use the endpoint printed on its `ready` line. Substitute either endpoint for `PATH` in the commands below.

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
