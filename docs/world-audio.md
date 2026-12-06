# Play the world audio pass

Open a SQLite world with the Panda viewer and choose **3D roads**. Middle-drag to pan, Alt+middle-drag to orbit, and wheel in toward the street. **Simulation → World audio…** opens master mute and volume. Volume starts at 70% and belongs to the current view session.

| View | What you hear |
|---|---|
| 3D perspective | Wind across open ground, stronger rustle near trees, and distant traffic close to major roads. Move in toward active traffic or walkers for individual engines and steps. |
| 2D map (Panda and Tk) | Subdued ambience plus nearby engines and footsteps around the center of the map. Pan to a street or sidewalk and zoom in to hear individual actors. Zooming out raises the listener and attenuates local sounds. |
| Paused simulation, hidden view or offscreen rendering | Silent. A missing device leaves the graphics and simulation playable. A missing sample disables that sound. |

On GraceLinuxBox, use the existing Panda runtime and matching SDK. Open the copy used for verification in this worktree, or substitute the path to another world.

```bash
cd /home/Grace/Coding/lanesimulator-world-audio
export PANDA3D_INCLUDE_DIR=/home/Grace/Coding/lanesimulator/build/panda-sdk/usr/include/panda3d
export EIGEN3_INCLUDE_DIR=/home/Grace/Coding/lanesimulator/build/panda-sdk/eigen-3.4.0
/home/Grace/Coding/lanesimulator/.venv/bin/python freeway_simulator.py --viewer panda --open-map build/audio-check/arcata.sqlite3
```

For a fresh checkout without the local verification copy, use `--viewer panda --scenario arcata --households 256` with the same entry point. The original machine's `run-3d` wrapper selects a different checkout.

## How the mix is bounded

The ground intersection of the center camera ray drives the ambience. The field indexes road and tree occupancy in 64-foot cells on map publication. Traffic falls off across 400 feet from highways, signed roads of 40 mph or above, and roads with four or more lanes. A road stays in the field until it is removed from the map. Wind increases toward trees within 150 feet. Height and native-map zoom reduce the levels. Bed gain follows its target with a 0.6-second time constant.

For local sounds the microphone sits partway from the orbit target toward the camera, following the camera's orientation and gaining altitude with it. OpenAL pans and attenuates mono sources in three dimensions. Cars enter within 175 feet and can remain assigned out to 200. Steps have a 78-foot cutoff. At orbit distances above 520 feet, individual voices fade away. Each walker has an independent gait phase and a step length between 2.34 and 2.58 feet. The mixer times each contact from measured travel between position samples. In a crowd, up to four nearby walkers contribute footfalls, with progressively softer contacts behind the closest walker. A new, waiting, stationary or teleported walker emits no step on that observation. Each selected engine tracks speed changes across consecutive observations. Under acceleration its note rises through a gear, while deceleration lowers pitch and volume. Cruising settles to a steady note. Road actors running at zero speed can idle. The parked layer, including stopped-bus presentation models and waiting passengers, never enters the sampler.

At most eight times per second, the renderer keeps the nearest eight active cars and eight non-waiting pedestrians as it visits their existing native buffers. They can be outside the camera frustum. The mixer owns at most two ambient beds, four engine voices and three step voices. Engine selection favors incumbent voices, and a retiring voice fades before reuse. The mixer never requests all resident, fleet or SQLite rows. Panda's asynchronous loader prepares the small samples. Mute, pause, replacement of the world and view teardown release active sounds.

On Linux with the same SDK exports, reproduce the presentation CPU comparison with this command. It exercises identical fixed vehicle poses, checks their fingerprint, and excludes simulation steps, parking refreshes, GPU drawing and economy ticks.

```bash
ALSOFT_DRIVERS=null /home/Grace/Coding/lanesimulator/.venv/bin/python tools/benchmark_world_audio.py --cars 1000 --frames 360
```

The engine timbre, distant traffic and gusts are synthesized placeholders. Walkers use one stone surface. Pedestrian height currently follows the native viewer's ground-level pedestrian representation. [Source manifest](../assets/world_audio/SOURCES.md) · [Panda3D positional audio](https://docs.panda3d.org/1.10/python/programming/audio/3d-audio)

## Automatic soundscape tour

Run `./demos/play-soundscape` on GraceLinuxBox, or open `demos/soundscape-tour.json` using File → Load on this branch. The title bar names each shot. The 71-second tour follows a red car through three all-way stops and then cuts to distant highway traffic. Listen for the falling engine note on approach, idle at the line, and rising revs on departure. Later shots pull away from the same car and return. It visits open grass, a stand of trees, a moving pedestrian, and a highway before pulling up into the native map view. The open ground and trees use different levels of the same synthesized wind loop. Reopen the demo to replay it. Its camera sequence is stored under `soundscape_tour` in the map.

## Six streets listening tour

Run `demos/play-six-streets`. Each stop lasts twelve seconds at the same master volume. The FDR path stages ten walker and ten car arrivals beside an eight-lane roadway. The stronger road bed masks most heel strikes. Downtown Manhattan follows the first car past fifteen walkers and three scheduled cars. The Dutch junction stages eleven cyclists, two people crossing on foot and two motor vehicles. The park footpath isolates one walker near trees, the neighborhood stop sign isolates braking and pulling away, and the car-free cycleway sends riders past in small groups.

The cyclists follow authored trajectories in these demos. Their mono tire/freewheel loops use at most two nearby positional voices. The other motor vehicles use the normal traffic simulation. The reference recordings informed the staging and mix. The audio assets and their origins are listed in `assets/world_audio/SOURCES.md`.
