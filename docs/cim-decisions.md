# Civilian decision policy

The authored city can use editable rules on their own or combine them with a local llama.cpp model. The only model decision in this branch is discretionary off time, when a resident can feasibly relax at home or at an open public venue. The decision trace records feasible options, their scores, the rule's choice, and the action selected.

## Decision tree

| Event | Eligibility and outcome |
| --- | --- |
| Work departure | Check the worker's current employer and trip. Compare viable walking, driving, and bus options by estimated time, parking experience, and preference for the current mode. The drive includes getting to the car and walking from parking. Ties keep the current mode if it is viable. The trip engine checks actual admission, parking, vehicle movement, and the fallback when conditions change. |
| Job assignment | Keep a valid assignment. For a vacancy, require reachability and rank the options by travel and workplace quality. |
| Low household food | Compare stock plus incoming food against the configured fraction of one day's demand. Dispatch an available resident to a reachable stocked market, with optional preference for greater stock. The grocery reservation and delivery rules settle the inventory. |
| Scheduled meal or care | Require a stocked provider with staff present. Rank feasible providers by travel and staffing. |
| Household reassessment | Rank reachable housing by quality, food access, workplace access, and care access. The existing moving threshold and vacancy checks decide whether a move can go ahead. |
| Off-duty window | Offer home leisure and reachable public options that fit before closing and bedtime. Use the duration, travel and going-out weights to score the fallback. A local model can choose between those feasible activities. Count leisure from arrival until the activity ends. |

Shift schedules, lunch slots, parking recovery, route learning, construction gates, queues and the resource ledger retain their engine rules. There is a separate eligibility rule for each hard constraint, such as a vehicle seat or a reserved parking space. [Traffic Simulator Decision Records Draft](https://chatgpt.com/space/page_6a5a08ba894081919ca7793bfae0d02a)

## Edit the weights

Copy `cim_decision_weights.json` and point `CIM_DECISION_WEIGHTS` at your copy. Partial JSON overrides inherit the defaults. The `*_travel` settings multiply minutes. Positive `*_bonus` settings reward the named attribute. Commute settings ending in `_minutes` are minute-equivalent penalties or limits. Housing weights are normalized together so the existing improvement threshold stays on its usual scale.

For example, raising `parking_experience_minutes` raises the estimated cost of driving after a recent parking problem up to `parking_experience_cap_minutes`. Increasing `commute_bus_minutes` makes walking or driving win more often. During Wednesday runs the exact weights used appear in `summary.json`.

Start the authored simulator with `CIM_DECISION_WEIGHTS` to enable the tree. Set `CIM_LLM_URL` to enable the leisure model. The endpoint accepts a loopback HTTP origin, and the model replies with a constrained option letter. Requests run synchronously at decision events and have a default 1.5-second wall-clock timeout and a default budget of 24 calls per city per simulated day. Both controls can be changed with `CIM_LLM_TIMEOUT` and `CIM_LLM_DAILY_CALLS`. A timeout, invalid response or exhausted budget uses the weighted choice.

```sh
llama-server --model /path/to/qwen2.5-1.5b-instruct-q4_k_m.gguf \
  --host 127.0.0.1 --port 8090 --n-gpu-layers 0 --ctx-size 1024 --parallel 1 --no-ui
CIM_DECISION_WEIGHTS=cim_decision_weights.json CIM_LLM_URL=http://127.0.0.1:8090 python freeway_simulator.py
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
