# New York City visual map

Run `python3 nyc_city_preview.py` from a checkout with the dependencies in
`requirements.txt` and the simulator's native Panda3D viewer set up. The gallery
opens on the Brooklyn waterfront. The desktop launcher also accepts
`python3 freeway_simulator.py --scenario nyc-parcels`.

| Key | View |
| --- | --- |
| 1 | Five boroughs and the source subway entrance points |
| 2, 3 | Brooklyn waterfront and East River panorama |
| 4, 5 | Main Street at Roosevelt Avenue and the Flushing subway entrance |
| F1–F5 | Manhattan, Brooklyn, Bronx, Queens, Staten Island, respectively |
| Tab | Station entrance in the last selected borough (initially Queens) |
| F6 | Flushing Bay |
| 9 | Flushing storefronts |
| Esc | Close |

To render the same views offscreen, run `python3 nyc_city_preview.py --smoke build/nyc-views`.
Install the matching Panda3D SDK headers and a C++ compiler for the shared native
viewer. Its first launch builds the local viewer library. The viewer reads
`PANDA3D_INCLUDE_DIR` and, for Eigen-enabled Panda3D builds, `EIGEN3_INCLUDE_DIR`.
The application reads its map and all visual assets from disk.

## Survey and artwork

The default `assets/nyc/visuals.sqlite3.xz` stores a losslessly compressed visual extract of the
delivered NYC SQL world at `cc2fa62d03ee429104871f0665094b61d66f8a86`.
Use `--world /path/to/NYC-World.sqlite3` to open the same layers directly from
the original world. The gallery expands its packaged copy to a temporary file, opens it in read-only mode and releases it after loading. An ordinary SQL world opens directly. Run
`python3 tools/extract_nyc_visuals.py NYC-World.sqlite3 new-visuals.sqlite3`
to reproduce the extract at a new path.

The survey contains 10,467 building records, 6,777 waterfront memberships, and
2,120 subway entrances. Seven fitted building families use the Harbor Beach and
Lantern Quay palette from O’Neill Cylinder. Courtyards, surveyed roof heights
and street-facing details use the local NYC footprints. Fallback buildings
retain their survey massing. Entrance art uses the recorded curb alignment.
Amber markers identify sites where the source could not establish a reliable
placement. The Flushing block retains its 1,341 saved trees, surveyed roadbed,
sidewalk finish, and schematic Main Street crosswalk.

NYC OTI supplied the building footprints, roadbeds, sidewalks and hydrography.
NYC Planning parcel records and © OpenStreetMap contributors supplied building
context. The entrance points come from the MTA subway entrance survey. The
delivered SQL retains the original identifiers and building evidence.
[NYC Open Data hydrography](https://data.cityofnewyork.us/d/pjs3-c3z5) ·
[NYC transportation structures](https://data.cityofnewyork.us/d/h9sf-7bej) ·
[OpenStreetMap attribution](https://www.openstreetmap.org/copyright).

The Brooklyn Bridge deck and other raised crossing models depend on roadway
height work under separate review. The gallery shows land-side road finishes
and continuous water at Brooklyn Bridge midspan. Its two-dimensional bridge
footprint excludes structure polygons from the building artwork. Live trains,
traffic simulation and the editor's saved-map workflow remain separate from
this static visual gallery.
