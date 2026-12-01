# Handoff: Lane C, Phase 1 (Ceren → Nisa)

File name: `docs/handoff/C-phase1.md`

## Done

- **Event graph** drawn with Graphviz: `docs/event_graph/event_graph.png` (source `docs/event_graph/event_graph.dot`). 6 events (Run, Arrival, StartCheckin, EndCheckin, StartSecurity, EndSecurity), the state change under each node, the delay on every edge (`0`, `tA`, `tC`, `tS`), conditions on the dashed (conditional) edges, and the terminating event E in the caption. Under each event name the matching `event_log` name is shown in grey (`ARRIVAL`, `START_CHECKIN`, `END_CHECKIN`, `START_SECURITY`, `DEPARTURE`; EndSecurity = `DEPARTURE`).
- One change to `docs/event_graph/README.md`: the `Run → Arrival` delay is now `tA` instead of `0`, because in `model.arrival_process` the first passenger arrives after one interarrival time. The README also points to the `.dot` source and how to redraw.
- **Section 2 (Conceptual model)** and **Section 3 (Event Graph)** written in `notebooks/drafts/lane-c.ipynb`, above the existing Section 9 cells (the Section 9 cells are unchanged).
  - Section 2: system sketch, entities, resources, state variables, delays, FIFO discipline, initial condition, why the run is terminating (ρ values), terminating event E, 7 assumptions, experiment design.
  - Section 3: the figure, how to read it, event / state-change table with the `event_log` names, edge table, and how the conditional edges map to SimPy resources.

## Where (file / function / notebook section)

- `docs/event_graph/event_graph.png`, `docs/event_graph/event_graph.dot`, `docs/event_graph/README.md`
- `notebooks/drafts/lane-c.ipynb`: first three markdown cells (draft header, Section 2, Section 3)
- Not touched: `animation.py`, `_demo_model.py`, the main notebook.

## How to run (command or cell)

Sections 2–3 are markdown only: open `notebooks/drafts/lane-c.ipynb` and render the cells.

Redraw the graph after editing the `.dot` file (needs the Graphviz `dot` binary):

```bash
dot -Tpng -Gdpi=150 docs/event_graph/event_graph.dot -o docs/event_graph/event_graph.png
```

## What I checked and results

- Every event, state change, edge, delay and condition in the PNG matches `docs/event_graph/README.md`.
- Event names match the `EV_*` constants in `model.py` one to one.
- `Run → Arrival` delay and the `[t < OPEN_TIME]` condition match the arrival loop described in `model.arrival_process`.
- Parameter values in Section 2 match `Config` (1.5 / 4 / 5 min, 5 desks, 3 scanners, `OPEN_TIME` = 1440, seed 42 + r) and `EXPERIMENTS`.

## Unfinished / TODO (by priority)

1. Lane A (Phase 2): once `model.py` is written, check that it matches the event graph (5 `event_log` entries per passenger, no arrivals after `OPEN_TIME`, run ends at E).
2. Last day: copy Sections 2–3 into the main notebook and change the image path from `../../docs/...` to `../docs/...`.

## Watch out / known issues

- The image path in the draft is relative to `notebooks/drafts/`. When the code is embedded into one notebook for submission, check that the image is still shown (or embed it as an attachment).
- `Arrival → Arrival` is drawn dashed because it is conditional on `t < OPEN_TIME`.
