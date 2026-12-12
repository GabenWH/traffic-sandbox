# Downtown Flushing commute replay

[Play the 12-second MP4](flushing.mp4) · [Street close-up](street.jpg) · [Neighborhood view](downtown.jpg)

The camera starts above Main Street and Roosevelt Avenue, then moves closer to the Flushing–Main St 7 station. The clip spans 08:15:00 through 08:15:11.95 in the five-borough home-to-work simulation. It contains 240 native 20 Hz pose samples for 607 individual walkers who entered the recorded area during those twelve seconds. The two views share one continuous clock. The native viewer instances the same pedestrian pawn as the Arcata viewer, from `native/viewer/actors.cpp`.

The included poses come from rerunning the full five-borough commute from 08:00, with all housing loaded. Each walker keeps the original resident ID, heading and route timing. The commuter benchmark uses TIGER street centerlines. For this replay, walkers following a street are drawn on its estimated right-hand sidewalk. A persistent per-person correction keeps neighboring model centers at least three feet apart. This display adjustment does not affect physical route choice, rail boarding or arrival time. [Frame-by-frame spacing check](spacing.json)

The static mesh uses 1,336 city building footprints, published roof heights where available, 72 clipped TIGER street polylines, 1,341 mapped street-tree points and all 14 mapped entrances and exits at the station. Building colors, facade details, tree shapes, crossing markings, entrance railings and sidewalk widths are schematic. The camera stays above ground.

## Local replay

From the repo root with the native Panda3D viewer dependencies, SciPy, Pillow and ffmpeg installed:

```sh
python tools/render_flushing.py benchmarks/nyc-housing/flushing/poses.npz build/flushing-replay
```

To capture the same frames from the five-borough C++ walking and train simulation again:

```sh
python tools/capture_flushing.py build/flushing-poses.npz
```

## Geographic sources

- [NYC building footprints and roof heights](https://data.cityofnewyork.us/d/5zhs-2jue)
- [2025 Census TIGER/Line Queens roads](https://www2.census.gov/geo/tiger/TIGER2025/ROADS/tl_2025_36081_roads.zip)
- [MTA subway entrances and exits, 2024](https://data.ny.gov/d/i9wp-a4ja)
- [NYC street tree census, 2015](https://data.cityofnewyork.us/d/uvpi-gqnh)
