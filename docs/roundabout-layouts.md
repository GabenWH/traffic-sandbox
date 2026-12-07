# Roundabout layout families

The five aerial references show two decisions that can be made independently. The first is how each approach splits into an entry and an exit. The second is which circulating lanes connect each entry to its permitted exits. A large central island can still have a single circulating lane. Adding another circulating lane changes how drivers select a lane, yield and leave the junction.

## Reading the five references

References follow the order of the supplied images. Family names below describe features to reproduce in the simulator. Exact dimensions, vehicle speeds and permitted movements would need a scaled plan or local signing.

| Reference | Visible features | Layout to reproduce |
| --- | --- | --- |
| 1 · Four zebra crossings in grass | Four two-way roads flare gradually. Each pair of entry and exit paths encloses a triangular green splitter. The crossings are set back from the teeth at the ring. | **Compact single-lane.** Trace the entry curb and exit curb separately. Leave space between crossing and yield row so the two markings communicate different decisions. |
| 2 · Wooded island with heavy traffic | Vehicles occupy side-by-side positions on a broad ring. Some approaches carry multiple streams, with lane markings and triangular separators visible near the mouths. | **Multilane.** Record each approach lane and follow its markings to the exits. The occupied lanes establish the need for parallel paths. The photo alone leaves some permitted lane movements unresolved. |
| 3 · Wooded junction with skewed arms | Leg angles and splitter lengths differ. A long curve brings the right-hand road into the circle. Broad planting and an open grass margin occupy the center. | **Skewed approaches.** Preserve each road's incoming heading and the space available on each side. Stretching four identical mouths into this footprint would misplace the entry and exit paths. |
| 4 · Large grass island with trucks | The island fills much of the junction diameter. Narrow stretches of circular pavement link widely spaced mouths. Long splitters separate the two directions well upstream. | **Large single-lane form.** Choose the circulating width from the vehicle path before sizing the center. Test a long vehicle entering from the curved western arm. The aerial gives no measurement of a mountable truck apron. |
| 5 · Urban junction with directional arrows | Broad approaches have lane-use arrows, marked islands and asymmetric connections. The paved space and lane assignments vary around the junction. | **Lane-assigned urban layout.** Record the permitted destinations for each entry lane. Trace the marked progression around the ring before deciding whether it needs concentric lanes, a spiral path or a separate turn lane. |

## Where geometry and behavior meet

In the simulator's right-hand traffic, a car follows a curved entry, yields to traffic already circulating counterclockwise, travels along the ring and diverges at its exit. The splitter separates opposing flows and helps turn the incoming vehicle away from a straight run through the center. A yield row spans the incoming lane at its decision point. A marked pedestrian crossing spans the approach and may be divided into two stages by a refuge in the splitter. The entry, exit and crossing can each have their own alignment. [FHWA roundabout overview](https://highways.dot.gov/safety/proven-safety-countermeasures/roundabouts) · [FHWA pedestrian and bicyclist intersection fact sheets, roundabouts](https://highways.dot.gov/media/10311#page=3)

A truck apron is a traversable surface beside the circulating roadway where a long vehicle's rear wheels can track inside its front wheels. A decorative paver border only establishes the island's visible edge. For a multilane layout, carry the upstream lane choice through the entire movement and give merging or crossing paths explicit conflicts. These features need geometry and vehicle behavior as well as pavement markings. [NCHRP Research Report 1043, *Guide for Roundabouts*](https://doi.org/10.17226/27069)

## Simulator baseline

- **Circulation and priority.** `add_roundabout_to_layer` in `roundabouts.py` splits a single circulating centerline at the entry and exit gates. All trips on a common arc reuse its lane object. Individual approach lanes get separate connectors into that shared ring. A merge names the circulating lane it joins and `yield_mark` follows the incoming lane back to the driver's control point. The setback is half a lane width, capped at half the available lane length on short approaches. [Junction traffic and merge behavior](JUNCTIONS.md)
- **Dimensions.** The junction radius describes the outer pavement. The circulating radius locates vehicle centers and the island radius locates the inner obstacle. The outer band is edge trim. Authored maps can override the circulating radius, island radius and outer band width independently. Generic lane-count fields on an approach describe that road's capacity. [Roundabout dimensions and routing](../roundabouts.py)
- **Rendering.** Approach surfaces meet the ring at the junction elevation. The corners, island pavers and planting feed the map and scene renderers. Splitter geometry needs clearance from the incoming connector and the adjacent exit. Painting a crossing becomes a pedestrian feature once the walking graph, refuge and vehicle interaction are connected. [Road and island meshes](../ui/scene_geometry.py) · [Walking network](SHARED_WALKING.md)

## Try the two single-lane layouts

Choose **File → Load** and open one of the maps below. Enable **Test traffic** and select outer road ends as sources and sinks. Follow one car from its approach fork through the yield point and out of a different arm.

| Example save | What to look for |
| --- | --- |
| [Compact four-arm](../saves/roundabout-compact.json) | The inbound and outbound one-way branches separate near the circle. Their path edges enclose a compact splitter on each arm. |
| [Large skewed four-arm](../saves/roundabout-rural.json) | The larger center and longer branches let each arm approach on its own heading. Compare the splitter length and entry curvature with the compact example. |

To regenerate both saves, run `python tools/build_roundabout_examples.py` from the repository root. The examples list the outer, circulating and island radii in world feet, the length and lateral spread of the approach forks, and the bearing of each arm. These are illustrative simulation dimensions. The aerials have no verified scale.

To author another single-lane layout, start from the closer save. Follow each road from the two-way approach into a one-way inbound branch. Shape the return branch from the ring back to the same outer fork. The space between the two curves determines the splitter footprint. Set the junction and circulating radii together, then run the route in both directions to check the entry and the exit. These maps demonstrate a vehicle layout. Pedestrian priority at a proposed crossing requires its own interaction model.

## Adding a variant

1. Record the arm headings, entry and exit lane counts, island footprint and circulating lane count. For each arm, note the splitter length and width, the yield position and any crossing or bypass. Keep unmeasured dimensions as tunable proportions in the example map.
2. Draw one legal trip from each approach lane to each permitted exit. Identify the exact merge target, parallel lane sections and diverge points. A bypass needs its own downstream merge. A spiral needs a continuous lane path from entry to exit.
3. Derive curb edges, islands and markings from those paths. Check the swept body of the largest simulated vehicle around the splitter nose, through the ring and out of the exit. Define any traversable apron separately from planted or raised surfaces.
4. Save a representative map and exercise every movement with **Test traffic**. Check busy entries for yielding, circulating vehicles for continuity across gates and queued exits for spillback. Compare the same saved map in both views at a common scale. Reopen it, check the saved geometry overrides and regenerate the same legal movements on the rebuilt graph.

References 1, 3 and 4 can share a single-ring movement model while exercising different approach geometry. References 2 and 5 are useful acceptance cases for multiple circulating paths and per-lane exit assignments.


### Divided approaches in Arcata

At Union Street on the north side of site 2, a 24-foot two-way road forks into two 12-foot one-way branches. The renderer identifies a fork by its directions of travel and approach headings. It joins the two outer shoulders to short sections of both branches, bounded by branch length and stem width. The grass median begins where the branches separate beyond the taper. The same geometry is used for other forks with this topology.

For a two-way approach directly touching the ring, the painted taper follows the last visible segment of the road divider. The Inspector’s **Intersection markings** checkbox controls local yield teeth, painted tapers and stop bars. Each intersection keeps its own setting when saved. Vehicles continue using the authored controls.
