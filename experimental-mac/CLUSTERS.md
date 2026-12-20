# Manhattan split junctions

The two road networks have different identifiers, controllers and travel demand.

## Native commuter scene

From the repository root on the configured Mac, launch `./run-manhattan.command`. This opens a standalone Panda window and uses CitySimulation, the native road engine and ScenePresenter. Loading the city can take several minutes. The initial camera is near City Hall. C returns to cars, J cycles through local signal locations, H shows the wider area and Space pauses. The average speed samples the active native car fleet, including stopped cars, after a 12 second warmup.

2,048 sampled households generate walking and transit trips. Separate, seeded background traffic uses local source and destination junctions, a six second spawn interval per source, an 18 mph cruise setting and a 450 car cap. This is synthetic demand. Building and entrance meshes cover the Lower Manhattan visual patch. The home and job sites remain census block locations.

The native scene uses the street and coordinate matches in review/manhattan-lights.json. Rebuild that file from the repository root with `python -m tools.bind_manhattan_lights PATH_TO_LPI_CSV PATH_TO_REV13_SQLITE` after generating the cluster report. The mapping needs the matching commuter map cache. Paired heads share a cycle with one native approach per slot. If a peer has no matching approach, it stays red during that slot.

## Metal experiment

In experimental-mac, after preparing the reviewed 200k pack, run the following with NumPy installed and the Metal helper built.

    python signal_clusters.py
    python -m unittest test_cluster_timing
    python cluster_trial.py
    python cluster_counts.py
    python speed_trial.py

The first step reads build/review-db-path. Regenerate after changing the reviewed map. Use `NYC_CLUSTERS=1` with run-nyc.sh or view_nyc.py to select the coordinated pack. Use results/clustered-scalar for the matching scalar reference. The reviewed baseline stays available by default.

The local results/cluster-test/index.html compares 80 seconds after a 1 second warmup. Counts include both heads of a split junction. Check low-volume cases across longer intervals before inferring a capacity problem. Signals are inferred, with no claim of reproducing official NYC timing.

The speed trial uses the cached Midtown sections and an independent 20 second warmup followed by 80 seconds at 20 ticks per second. Each active vehicle tick counts equally, including zeros. The third trial tests a 16 mph cruising maximum and a 9 mph non-through turn maximum only on those sections. This trial leaves both saved packs unchanged. The sample is too short and geographically limited to establish a citywide or time-of-day calibration.
