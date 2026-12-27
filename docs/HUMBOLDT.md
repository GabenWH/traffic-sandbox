# Humboldt Bay

Explore the Cal Poly Humboldt campus, the Old Town waterfront in Eureka and the
streets of Arcata and McKinleyville. The regional map traces one drive along
US 101 in gold. Blue dots mark four Redwood Transit System reference stops.

![Campus paths and Founders Hall from the Panda3D viewer](humboldt-campus.png)

From the repository root, with Python 3.12 and Tk installed, run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python freeway_simulator.py --scenario humboldt
```

This scenario uses the Panda3D wheel. The map works offline without a database
service or a native SDK build. Cars illustrate scale and lane placement. Use the
separate Arcata workday for live traffic. No regional household demand, time
estimates or traffic counts are inferred from this scene.

| Key | Destination |
| --- | --- |
| 1 | Cal Poly Humboldt, Library Circle and Founders Hall |
| 2 | Arcata, Northtown |
| 3 | Old Town Eureka |
| 4 | McKinleyville, Central Avenue |
| 5 | Sunset Avenue at L K Wood |
| 6 | Carson Mansion |
| 7 | McKinleyville residential street |
| 8 | Hinarr Hu Moulik, interpreted east building |
| 9 | Bay overview, north to the right. Click within the mapped area to explore |
| 0 | Samoa Bridge |
| F1 | Manzanita Street pavement, McKinleyville |
| F2 | 16th and H crosswalks, Arcata |

Use the arrows to move, Q/E to orbit, the wheel to zoom and O to switch to an
overhead view. B toggles the Sunset study. Esc exits. Selecting a place or
panning beyond a district rebuilds local geometry and can pause for a few
seconds. The overview draws simplified building marks. Local views use
terrain triangles, merged road surfaces, fitted shells and twelve reusable tree
meshes. Close views add windows, porches, hedges, yards and shadows.

## Pavement detail

F3 through F8 open H Street, G Street, 11th and F, Alliance Road, Elk River
Road and US 101 respectively. Use minus or equals to preview a global 0–100
wear level in ten-point steps from 50. Backspace restores segment wear.
L toggles a separate cooler, dimmer daylight balance. Neither preview is saved.

Press P, pan with the arrows and check the nearest road ID under the crosshair.
Tab selects wear, patch coverage, sealant or paint fade. Comma and period adjust
the selected field by five points and leave global preview mode. Delete restores
one segment’s defaults. Enter saves all edited segments in
`~/.traffic-sandbox/humboldt-surfaces.json`. Move that file aside with the
viewer closed to discard the layer. Unknown or invalid files disable saving.

These are art-directed examples, not surveys or measured pavement ratings.
Urban segments use stable ID-based presets, including contrasting finishes
on adjacent H Street segments. Highways and selected rural corridors use
distinct defaults. The merged pavement uses a one- or two-foot grid of nearby
centerlines weighted by width, so junction boundaries are approximate. Decks
and markings carry explicit road IDs. Markings fade only where the underlying
map has them. The G Street view has no modeled yellow line. The orange proposal
remains unweathered. Surface settings do not affect weather, traction or routing.

`python tools/build_humboldt_pavement.py` procedurally bakes the aggregate,
repair, crack and sealant channels in road_masks.png and the chips in paint.png
using NumPy and Pillow. The shader reuses the existing road faces. No photographs
are used as textures. Pillow is only required to regenerate the images.

## Editing an Arcata intersection

The Humboldt viewer reads a regional extract. It has no editing tools or
write-back. For Arcata, open an independent copy of
`saves/Arcata-elevation-parking.json` using
`python freeway_simulator.py --viewer tk --open-map <copy.json>`. Select
**Inspect**, click the center of a junction and confirm its ID. Use **Apply**
on a supported field, check **Routing check**, then **File → Save…** to a
new filename. For example, Sunset Avenue at L K Wood is OSM node 85747886
at save coordinates (−1675.48, −4686.39) feet. X and Y are read-only.

The regional builder reads the canonical Arcata JSON and retains limited
junction fields. Saved editor changes do not propagate automatically. County
centerlines outside Arcata lack the editable city, lane connections and
persistent junction records required by the editor.

## Reading the map

The 6,726 network pieces include Arcata's 1,219 saved roads, county centerlines,
six Hammond Trail pieces and eight approaches where divided roads meet a single
county line. Twenty-four pieces have bridge evidence. Bridge clearances, piers,
lane markings, crosswalks and curb widths are illustrative. Sidewalks are
assumed along most local streets unless explicitly excluded. They do not create
pedestrian routes. The 36,437 polygons represent 36,435 building IDs. Three
stacked records are suppressed when drawing. Most heights, all decorative
facades, yard limits and landscaping are estimates. The two inherited
self-intersecting centerlines remain in the source geometry.

**Bike study.** White edge lines and occasional bicycle symbols indicate mapped lanes. Symbol spacing is illustrative. Green conflict patches require site evidence and none are assumed here. Orange is a hypothetical
continuation on two sections of Sunset Avenue, ways 26321006 and 582320415.
The source lacks a continuous lane tag there. This may reflect incomplete
mapping. The [Annie and Mary Trail report](https://www.cityofarcata.org/DocumentCenter/View/9430/Annie-and-Mary-Trail-Project-Report#page=38)
and [Sunset and L K Wood study](https://cityofarcata.org/DocumentCenter/View/13708/Bike-Ped-Sunset-LK-Wood---GHD-1123?bidId=)
provide local crossing context. The overlay illustrates continuity only.
Available right of way, grades, turn conflicts and actual striping need site
verification. The overlay leaves the saved alignment, motor graph and lane
counts intact. Between OSM nodes 288369141 and 85747886 the facility-only
query returns no baseline chain and about 506 feet in the study. This query
ignores mixed traffic, turn restrictions and many types of bike facilities.
It cannot establish a safe route.

**Campus.** The [campus access map](https://www.humboldt.edu/sites/default/files/2023-04/campusaccessmap.pdf)
and [library directions](https://www.humboldt.edu/library/building/directions-floor-maps)
inform place names and adjacency. Walks are original schematic paths fitted
between shells. [Housing](https://www.humboldt.edu/housing-reslife/cost-options/housing-options/hinarr-hu-moulik),
[site planning](https://www.humboldt.edu/sites/default/files/facilities-management/2024-05/combineddeirwithappendices1.pdf)
and the [campus report](https://www.humboldt.edu/sites/default/files/clery-act-compliance/2026-10/2026-asfsr.pdf#page=90)
inform the provisional identification and seven-level treatment of Hinarr Hu
Moulik East. The west building and a continuous Humboldt Bay Trail link to
Library Circle are unresolved. Neither housing capacity nor occupancy is
assigned. [Carson Mansion](https://en.wikipedia.org/wiki/Carson_Mansion)
uses a location-matched shell with original stylized turrets.

**Transit.** See the [RTS service](https://hta.org/agencies/redwood-transit-system)
and [stop relocation notice](https://hta.org/news-story/bus-stops-are-moving-2026).
The [Arcata Transit Center](https://en.wikipedia.org/wiki/Arcata_Transit_Center)
and [Central and School](https://busmaps.com/en/usa/public_transit-stop-Central-Ave-School-Rd-SB-Stop-11633123012990557446)
supplement the two directional Eureka references. Positions are approximate.
The gold drive is independent of the bus service. No schedule or bus routing is bundled.

## Reusing the data

Read `assets/humboldt/region.json.gz` as gzipped JSON or use `ui.humboldt.Region`.
Coordinates are feet relative to longitude −124.07482596646707, latitude
40.86579331856288, with east and north positive. Negate Y for save coordinates.
Use `project` and `unproject` for WGS84 conversion. The region spans
124.24°W to 124.00°W and 40.736°N to 41.004°N.

* Roads keep the exact Arcata save ID, or use `hum2019:<record>:<piece>` with
  a one-based DBF record and zero-based clipped piece. OBJECTID repeats.
  `join:<record>:<OSM way>` identifies a taper. The six other reviewed
  boundary pairs snap within 65 feet. Join on `start` and `end`. County
  nodes use endpoints rounded to 0.01 ft. Line crossings never imply junctions.
  Fields `f` and `r` are directional lane counts or availability for paths.
  County classes are mapped for display and retained in `tags.functional`.
* Building keys are `(id, part)`. IDs use `osm-building:way:<id>`,
  `osm-building:relation:<id>` or `ms-ca:v1:<building_id>`.
  Geometry is an exterior ring followed by an array of hole rings.
* `ui.humboldt_places.CAMPUS` maps `cph_hinarr_hu_moulik` and
  `cph_library_circle` to shell IDs and display points. Only Library Circle
  has a road anchor. For directed connectivity use
  `shortest(graph(region.roads.rows), ANCHORS["eureka"], ANCHORS["mckinleyville"])`
  from `ui.humboldt_routes`. Results are feet and ordered road IDs.
  New source versions require rechecking anchors, seams and study ways.

## Attribution and build inputs

The derived regional database is distributed under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
Keep the database notices, attribution, source links and build instructions
with redistributions. The viewer contains no downloaded 3D models.

* © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
  Use the checked-in `saves/Arcata-elevation-parking.json` and
  `benchmarks/arcata/{arcata-roads-2026-06-01.json,arcata-city-boundary.osm}`.
  See the [benchmark notes](../benchmarks/arcata/README.md). The city boundary
  excludes county duplicates. Overlapping Microsoft shells are excluded.
* Humboldt County Building & Planning, Highways and Roads, 2019-02-01.
  [Pinned mirror and original metadata](https://github.com/mxblsdl/hum_streets/tree/6043488a14ac5ddc469a792c37b21d50f1f69c22/transport).
  See the [mirror license](../assets/humboldt/licenses/hum-streets.txt).
  The county provides these data for planning only, disclaims liability and
  makes no accuracy or completeness guarantee. The law takes precedence.
  NAD27 California zone I (EPSG 26741) was transformed using PROJ 9.8.1,
  NAD27 to WGS84 (6). Datum shifts and stale 2019 alignments can offset
  roads from buildings. Private records are excluded except Hammond Trail.
* © Microsoft, [US Building Footprints](https://github.com/microsoft/USBuildingFootprints),
  ODbL. [California Parquet snapshot](https://github.com/thefazzer/structric-raw-datasets/releases/download/v1.0.0/buildings_raw.parquet)
  SHA256 `ed8b89064022e614a0943c64042711ae58e03b3347eda4e4e9c01d2d2f93241c`.
* [Natural Earth 1:10m land](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/ca96624a56bd078437bca8184e78163e5039ad19/geojson/ne_10m_land.geojson),
  public domain. The land complement in `coast.geojson` uses the same water
  color and triangle clipping as NYC. Generalization omits smaller islands and
  channels and can misplace the shore near buildings and bridge approaches.
* `ground.npz` stores tenths of feet at 40-foot intervals. Interpolate and
  smooth the Arcata road heights and zero shoreline with sparse spot controls
  from [KACV](https://www.airnav.com/airport/KACV) and published place elevations
  for [McKinleyville](https://en.wikipedia.org/wiki/McKinleyville,_California),
  [Cutten](https://en.wikipedia.org/wiki/Cutten,_California),
  [Myrtletown](https://en.wikipedia.org/wiki/Myrtletown,_California),
  [Samoa](https://en.wikipedia.org/wiki/Samoa,_California),
  [Humboldt Hill](https://en.wikipedia.org/wiki/Humboldt_Hill,_California),
  [Fieldbrook](https://en.wikipedia.org/wiki/Fieldbrook,_California),
  [Bayside](https://en.wikipedia.org/wiki/Bayside,_California),
  [Blue Lake](https://en.wikipedia.org/wiki/Blue_Lake,_California) and
  [Eureka](https://en.wikipedia.org/wiki/Eureka,_California). This synthetic
  surface lacks a common surveyed vertical datum. Do not use it for grades,
  flood modeling, engineering or navigation.

## Rebuild and verify

Keep all shapefile sidecars together. Only the rebuild requires the extra
packages in the first command. Use the pinned snapshots above. The checked
build used NumPy 2.5.5, Shapely 2.2.0 and Panda3D 1.10.16.

```sh
.venv/bin/python -m pip install pyshp==2.3.1 pyproj==3.8.0 pyarrow==27.0.0 scipy==1.18.1
.venv/bin/python -m tools.build_humboldt transport/humtranssp27_20190201.shp buildings_raw.parquet ne_10m_land.geojson
.venv/bin/python -m unittest discover -s tests -p test_humboldt.py
.venv/bin/python freeway_simulator.py --scenario humboldt --capture-humboldt shots
```

Capture uses headless EGL at 1536 × 960. Compare street-plain and street,
then sunset-plain, sunset and sunset-proposal. Plain captures use the same
extract without detailing. They are visual controls, not historical photos.
The console reports mesh build time and the mean of eight static render
submissions after one warmup. An offline llvmpipe run drew 259,567 campus
triangles (4.77 s build, 29 ms per submission) and 158,033 overview triangles
(0.93 s, 26 ms). These short runs exclude interactive panning and simulation.
No physical GTX 1070 measurement is available.

## Editable Arcata game on this branch

Launch the production game using Python, Tk and the matching Panda3D C++ SDK
described in [the native setup](../native/viewer/README.md).

```sh
python freeway_simulator.py --scenario arcata --households 512
```

Click **3D roads**. The map uses the actual workday and may initially show only
parked cars. At 512 households the seed 42 test scheduled the first departure
about 308 simulated seconds after startup. Omit the household option for the
standard population. The same renderer is available through **Open map** and
`--open-map saves/Arcata-elevation-parking.json`.

With the 3D viewport focused, F9 compares original and coastal static materials.
F11 and F12 lower and raise wear preview. F10 clears the preview and reloads the
regional segment settings by full road ID. F9 also hides decorative roadside
planting and walk surfaces. The game's pedestrian lane paths determine where
the walks appear. These paths may reflect importer defaults. On mapped bicycle
roads the game draws white edge lines within the existing road width. The
regional exhibit has room for white stencils on its wider mapped lane strips.
Neither view assumes any green conflict paint.

The game keeps the native vehicle snapshot, instancing, dimensions, paint,
signals, camera, editor and route heights. The shared simplified passenger body
uses the H Street geometry. The detailed separate NYC fleet is not bundled.
Existing truck, bus and pedestrian batches are retained. The regional
`--scenario humboldt` remains a visual reference and has no countywide
editable runtime. A visual preference file affects neither saved topology nor
commute demand. The grass, window and roof colors, roadside trees and pavement
conditions are illustrative.

## Recorded motion

With the same SDK, FFmpeg with libx264 and the Panda3D EGL module available,
run the following with a local pack. Choose an unused output filename. The
export writes the first frame to a PNG with the same stem.

```sh
python humboldt_replay.py trace600.json junction.mp4 --size 1080
```

The white frame encloses 500 m by 500 m. North is up. The export adds margins
for the title, attribution and clock. It disables all illustrative cars and
submits one recorded snapshot to the native actor batches per video frame.
All offscreen actors remain in the trace. No interpolation or turn prediction
is applied. The regional map is context for the supplied motion, with
approximate building heights and draped roads. Confirm the source network,
bridge heights and connector coverage before analyzing any particular junction.

A pack is UTF-8 JSON with the following fields.

* `hz` must be 20. `origin` and `scale` must match the longitude/latitude origin
  and feet per degree in `ui/humboldt.py`. The live Arcata import uses
  `axis: "north"`. The Y-reflected elevation save uses `axis: "south"`.
* `source` and `label` identify the run and camera. `center` is an x,y pair in
  source feet and `start` is in simulated seconds.
* `vehicles` maps string IDs to kind, color, length and width in feet.
  Truck shapes can be specified separately. `frames` holds an array per tick
  with one [ID, x, y, headingX, headingY, signal] row per active vehicle.
  Heading is a unit vector. Signal uses native codes 0 through 3 for off,
  left, right and hazards. Empty frames are valid.
* Optional `deck_offsets` gives deck height above regional ground in feet
  for every tick and pose, in matching order. Without it vehicles follow
  ground. Elevated spans require supplied height evidence.
* Optional `surfaces` contains supplemental ground polygons with `kind` equal
  to road, connector or shoulder and `ring` holding source x,y pairs.
  Paved polygons join the existing surface and shoulders remain below it.
  No additional links are inferred or written to the simulation.
