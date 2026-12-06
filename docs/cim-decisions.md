# Civilian decision policy

The authored city can use editable rules on their own or combine them with a
local llama.cpp model. Both planners select from engine-authored actions.
The city checks routes, schedules and eligibility before applying a plan.
The decision trace records the options, proposed and weighted choices, and outcome.

## Decision tree

| Event | Eligibility and outcome |
| --- | --- |
| Work departure | Check the worker's current employer and trip. Compare viable walking, driving, and bus options by estimated time, parking experience, and preference for the current mode. The drive includes getting to the car and walking from parking. Ties keep the current mode if it is viable. The trip engine checks actual admission, parking, vehicle movement, and the fallback when conditions change. |
| Job assignment | Keep a valid assignment. For a vacancy, require reachability and rank the options by travel and workplace quality. |
| Low household food | Compare stock plus incoming food against the configured fraction of one day's demand. Dispatch an available resident to a reachable stocked market, with optional preference for greater stock. The grocery reservation and delivery rules settle the inventory. |
| Scheduled meal or care | Require a stocked provider with staff present. Rank feasible providers by travel and staffing. |
| Household reassessment | Rank reachable housing by quality, food access, workplace access, and care access. The existing moving threshold and vacancy checks decide whether a move can go ahead. |
| Construction dispatch | Rank reachable work sites with open crew slots. The city checks that the worker is still available before dispatch. |
| Off-duty window | Offer home leisure and reachable public options that fit before closing and bedtime. Use the duration, travel and going-out weights to score the fallback. A local model can choose between those feasible activities. Count leisure from arrival until the activity ends. |

Shift schedules, lunch slots, parking recovery, route learning, construction gates, queues and the resource ledger retain their engine rules. There is a separate eligibility rule for each hard constraint, such as a vehicle seat or a reserved parking space. [Traffic Simulator Decision Records Draft](https://chatgpt.com/space/page_6a5a08ba894081919ca7793bfae0d02a)

## Edit the weights

Copy `cim_decision_weights.json` and point `CIM_DECISION_WEIGHTS` at your copy. Partial JSON overrides inherit the defaults. The `*_travel` settings multiply minutes. Positive `*_bonus` settings reward the named attribute. Commute settings ending in `_minutes` are minute-equivalent penalties or limits. Housing weights are normalized together so the existing improvement threshold stays on its usual scale.

For example, raising `parking_experience_minutes` raises the estimated cost of driving after a recent parking problem up to `parking_experience_cap_minutes`. Increasing `commute_bus_minutes` makes walking or driving win more often. During Wednesday runs the exact weights used appear in `summary.json`.

Set CIM_PLANNER to hybrid to enable special-trip planning while ordinary
decisions start with weights. Model requests default to an eight-second
timeout and 24 calls per city per simulated day.
```sh
llama-server --model /path/to/qwen2.5-1.5b-instruct-q4_k_m.gguf \
  --host 127.0.0.1 --port 8090 --n-gpu-layers 0 --ctx-size 4096 --parallel 1 --no-ui
CIM_PLANNER=hybrid CIM_DECISION_WEIGHTS=cim_decision_weights.json CIM_LLM_URL=http://127.0.0.1:8090 python freeway_simulator.py
```

## Run Wednesday locally

The runner verifies the flat north-up Arcata map against the original workweek checksum. It creates a fresh Wednesday cohort and can load matching Monday and Tuesday parking observations. The event trace and summary cover the full day. `--daily-calls 0` gives the same scenario a tree-only comparison.

```sh
python tools/run_arcata_wednesday.py \
  --map /path/to/Arcata-rebuilt-flat-north-up.json \
  --parking-history /path/to/parking-history.jsonl \
  --weights cim_decision_weights.json \
  --output /path/to/arcata-wednesday-output
```

The previous CPU run used llama.cpp `b13024` and [Qwen2.5-1.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) with model SHA-256 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`.

## In-engine planner modes

Set CIM_PLANNER to weighted, hybrid, or model-all. Set CIM_LLM_URL to an
HTTP loopback llama.cpp origin, CIM_LLM_TIMEOUT to its request timeout in
seconds, and CIM_LLM_DAILY_CALLS to the maximum calls per simulated day.
With no planner configuration the simulator keeps its existing defaults.

Hybrid uses the weights for ordinary choices. Special and group trips,
material itinerary interruptions, and renewed parking friction on multiple
days can use the model. Model-all gives ordinary choices to the same
adapter when they have alternatives. The city admits and commits proposals on
its own thread. Pending calls have a four-request limit and a two-minute
simulated expiry.

Group and special itineraries require a model plan before any dispatch.
The model can defer. Overflow, expiry, stale replies and a reload of an
unresolved model request defer a new trip without selecting a weighted
substitute. A disruption to an active group itinerary preserves completed
stops and can request a new model plan for the remaining commitments. An
individual routine can fall back to weights and make a small repair that
preserves its commitments.

The city.cim_itineraries.request entry point takes participating resident
IDs, up to eight ordered ItineraryStop goals, and a simulated deadline.
A stop can list up to three alternative sites for the same goal, a minimum
stay and a latest arrival. A group requires agreement from every participant,
and each car occupant needs car consent. Native bus queues allocate seats.
A trip can use an engine-registered bicycle for one rider. Register it with
city.fleet.add_bicycle and pass its ID as bicycle when requesting the trip.
Cycling uses native road movement, a 12 mph cap, an eligible shared street
route, and existing parking capacity. Motorway and trunk segments are
excluded along with streets above 35 mph.

Individual service stops can request a meal or care at an eligible staffed
provider. Arrival joins the same queues as an ordinary visit. Existing
inventory rules supply the meal or treatment, and the itinerary advances
after the service completes. A closed, unstocked or stale provider can
trigger a replan. Queued services, active bicycle legs and accepted remaining
steps use the existing SQLite checkpoint records.

The Wednesday tool accepts --planner model-all for a synchronous,
reproducible model exercise. Its default leisure-replay preserves the
published one-letter Arcata experiment and its 1.5-second timeout.
Embedded gameplay uses background requests and requests direct model replies.
