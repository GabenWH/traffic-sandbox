# Manhattan home-to-work mode choice

Launch `python freeway_simulator.py --scenario manhattan` or run the headless comparison with `python tools/manhattan_commutes.py --households 2048 --seed 42`. The desktop and benchmark use the same authored-city residents, household and workplace records, native sidewalk network, and timetable. Change `--households` on either command to vary the sample size. Use `--scenario manhattan-replay` for the earlier station-demand replay.

## Population and departures

The 2023 Census LODES New York primary-job file has 490,265 jobs whose home and work blocks are both in New York County. The extract retains all 356,471 published block pairs and their counts. Each sampled worker gets a persistent household and a workplace at the corresponding block's internal point. Co-located workers share a modeled building, and mixed-use blocks have separate doors. These coordinates identify blocks, not individual addresses.

The 2024 ACS one-year survey estimates 914,910 employed county residents, including people working from home. Of these, 468,038 reported leaving home between 05:00 and 09:00. The model applies that countywide fraction to the 490,265 jobs, samples jobs without replacement, then draws departure times within the reported half-hour bins. Geography and departure time are independent in the model. Each cim compares a connected walk with walking to a station, waiting, taking scheduled trains and walking to the assigned job. Cars, buses and taxis are outside this two-mode experiment.

## MTA comparison

The MTA reference is estimated **subway entries from 08:00 inclusive to 09:00 exclusive** on an average September 2026 Wednesday, across distinct Manhattan origin and destination complexes. The comparison counts the actual time a simulated passenger reaches the starting station. Each person counts once, regardless of transfers. Regional train trips are excluded from the subway count. The simulation retains a subway choice separately from an entry, so a resident still walking to the train at 09:00 can count as choosing rail without counting in that hour.

The MTA figure covers all trip purposes and residential origins. The simulated cohort covers one outbound commute for workers who both live and work in Manhattan and leave between 05:00 and 09:00. It excludes visitors, connecting travelers, and other trips. A sampled train carries only the simulated people, so capacity effects at the extrapolated population remain untested. Compare the two figures as a measure of scale and inspect the breakdown by origin complex.

## Rebuild the independent inputs

Download the three inputs and run `python tools/prepare_manhattan_commutes.py OD.csv.gz XWALK.csv.gz ACS.json benchmarks/manhattan/commutes`. The extract, departure table and source hashes are bundled for offline runs.

- [Census LODES primary jobs, 2023](https://lehd.ces.census.gov/data/lodes/LODES8/ny/od/ny_od_main_JT01_2023.csv.gz)
- [Census block crosswalk](https://lehd.ces.census.gov/data/lodes/LODES8/ny/ny_xwalk.csv.gz)
- [ACS 2024 one-year tables B08301 and B08302, New York County](https://api.censusreporter.org/1.0/data/show/acs2024_1yr?table_ids=B08302,B08301&geo_ids=05000US36061)
- [MTA origin–destination ridership estimates](https://data.ny.gov/d/28vm-gjqr)

## Full population and live-city checks

Run `python tools/manhattan_population_replay.py` for the complete synthetic population of 250,804 morning commuters. The benchmark computes each person's direct walk and both station walks using the native sidewalk graph and calls the same C++ timetable choice as the live city. With clear sidewalks it evaluates walking times from path lengths at 4.4 feet per second. It feeds individual station entries to the native trains in time order and enforces their capacity. The complete-population run omits pedestrian animation, road traffic and crowd interference.

Two separate live-city runs exercised the household scheduler and native moving walkers. Seed 42 gave 1,756 rail choices and 292 walking choices across 2,048 households. Seed 73 gave 881 rail choices and 143 walking choices across 1,024 households. The respective 08:00–09:00 counts were 980 and 490 entries. Both projected to 120,014 when rounded.

[2,048-household run](city-2048.json) · [1,024-household run](city-1024.json)

## Result for all 250,804 modeled workers

| Measure | Result |
|---|---:|
| Chose rail for the home-to-work trip | 215,341 |
| Chose to walk all the way | 35,334 |
| Could reach work by neither available mode | 129 |
| Modeled Manhattan subway entries from 08:00 to 09:00 | 120,407 |
| MTA estimate for the same hour and station scope | 163,700.96 |
| Modeled minus MTA | −43,294 (−26.45%) |

Every modeled rail passenger completed the train portion. There were 366,612 boardings including 151,271 transfers. At Grand Central–42 St the model counted 2,268 subway entries against 11,883 estimated by the MTA. At Times Sq–42 St/Port Authority it counted 1,159 against 11,511. People arriving from outside Manhattan and continuing by subway are one source of trips missing from this cohort. These comparisons do not identify how much of the difference comes from each missing trip purpose or routing assumption.

[Complete results for all 121 subway complexes](population.json)
