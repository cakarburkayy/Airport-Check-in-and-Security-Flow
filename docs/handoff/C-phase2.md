# Handoff: Lane C, Phase 2 (Nisa → Burkay)

File name: `docs/handoff/C-phase2.md`

> These notes record the Phase 2 prototype. The Stage C follow-up at the end of this file describes the current replay and verified output.

## Done

- **`animation.state_at(run, t)`**: replays `RunResult.event_log` up to time `t` and returns the check-in queue (FIFO order), the desks, the security queue, the scanners, and the number departed. Each desk / scanner is a fixed slot (`None` = idle), so a passenger stays in the same box during service.
- **`animation.animate(run, out_path, step, fps, max_time)`**: matplotlib `FuncAnimation` + `PillowWriter` GIF.
  - Layout: check-in queue → desks → security queue → scanners → exit.
  - Busy boxes are red, idle boxes green.
  - Top line: clock, whether arrivals are open, Qc, Qs, number in the system, number departed.
  - Queues longer than `MAX_DOTS = 40` show a `+k` label.
  - The state is updated incrementally between frames, so the log is read once. The end time is always the last frame.
  - It draws on its own `Figure`, so it does not change the notebook's matplotlib backend or leave pyplot figures open.
  - If `event_log` is empty but passengers were served (`LOG_EVENTS = False`), `state_at` / `animate` raise a `ValueError` instead of animating an empty system.
- **`notebooks/drafts/lane-c.ipynb`**: draft of notebook Section 9 (explanation + cells). `_demo_model.pick_model` uses the real model if `run_simulation` works; otherwise it uses the temporary `notebooks/drafts/_demo_model.py` and prints a WARNING naming the function that is not ready. A sanity-check cell asserts 5 events per passenger and departed at the end = passengers served.
- **`tests/test_animation.py`**: tests with a hand-written event log and a small SimPy tandem-queue fixture.

## Where (file / function / notebook section)

- `src/airport_sim/animation.py`: `state_at`, `animate`, `_Replayer`, drawing settings at the top (`MAX_DOTS`, colors)
- `notebooks/drafts/lane-c.ipynb`: Section 9 draft
- `notebooks/drafts/_demo_model.py`: TEMPORARY demo run, delete when the model works
- `tests/test_animation.py`

## How to run (command or cell)

```bash
python -m pytest -q tests/test_animation.py
```

In the notebook (or run `notebooks/drafts/lane-c.ipynb` top to bottom):

```python
from airport_sim import animation, model
from airport_sim.config import Config
run = model.run_simulation(Config(), 42)
animation.animate(run, out_path="results/animation.gif", step=5.0, fps=15)
```

## What I checked and results

- `pytest tests/test_animation.py`: 10 passed (whole branch: 19 passed, 1 skipped; the skipped one is the model smoke test). `tests/test_demo_model.py` checks that `pick_model` takes the real model only when the needed functions work, and that other errors are not hidden by falling back to the demo. Delete it together with `_demo_model.py`.
  - Hand example: the state at given times, a freed desk reused by the next passenger, events exactly at `t` applied, input order does not matter.
  - SimPy fixture: at every minute, nobody waits while a server is idle; in system + departed = arrived; incremental state = state from scratch; everyone has departed at the end.
  - GIF: frame count, the `+k` label for long queues, backend unchanged, the end state is the last frame.
- With the demo run (baseline 5 desks / 3 scanners, seed 42): `step = 5`, `fps = 15` gives about 330 frames (~20 s), about 3 MB, and runs in under a minute. At t = 600 min the security queue has 23 passengers and all 3 scanners are busy, as expected for an unstable station.
- **Not checked yet:** the GIF from the real model (the model does not exist yet).

## Unfinished / TODO (by priority)

1. When `model.run_simulation` works: run `notebooks/drafts/lane-c.ipynb` and **check that it prints `Run from: real model`** (not the demo WARNING) and that the sanity-check cell passes. Check that the GIF looks like the demo run, then delete `_demo_model.py`. If `state_at` raises "no free desk", the model's `event_log` order or content does not match the config. Compare it with the event graph.
2. Phase 3 (finish the animation): layout and speed for the demo; optionally a short `max_time = 180` GIF of the first hours and an MP4 (`FFMpegWriter`, needs ffmpeg); notebook Section 9 final text.
3. Optional: `animate_pygame` (live playback). It is still `NotImplementedError`.

## Watch out / known issues

- The GIF is embedded in the notebook when shown with `IPython.display.Image`, which makes the `.ipynb` several MB. If the file gets too big, use a larger `step` or show only the first hours. `*.gif` and `results/*` are gitignored on purpose.
- Windows with a very long folder path: Pillow can fail to load its DLL ("file name too long"). Use a virtual environment in a short path.
- `animate` needs `LOG_EVENTS = True` (the default). Replications in Lane B can turn it off for speed, but the run that is animated needs it.
- **Merging into the main notebook:** the draft runs from `notebooks/drafts/`. In `notebooks/Airport_Checkin_Security.ipynb`, `../../src` → `../src` and `../../results` → `../results`; remove the `_demo_model` import and `sys.path.insert(0, '.')`.
- The demo run takes `sim_end_time` from the last departure, like the real model should. The demo GIF is not a result and must not be described as one.
- Ceren's Phase 1 event graph work (`docs/event_graph/`) goes on the same branch `lane-c/design`. Pull before you continue.

## Stage C follow-up

The Lane C draft now contains Sections 2, 3 and 9. Sections 2–3 reuse the team's concept and Graphviz drawing. The graph shows closure at the admission horizon and checks each proposed arrival time against the exclusive cutoff. Initialization, closure and termination are outside the passenger event log.

Section 9 imports the production SimPy model directly. A terminal frame shows counts for every event type since the previous frame, queue lengths and overflow, resource occupancy and passenger IDs, admission status, and the simulation clock. The final frame shows the exact run end. The temporary draft model and its fallback tests have been retired. The regular animation tests now exercise the production simulator.

The baseline with seed 42 records 4,790 passenger events and serves all 958 passengers. The GIF replay has 326 frames and runs for 33.5 seconds with a one-second final frame. There are 109 passengers in the terminal at closure and zero at the end. PNG rendering uses Graphviz. GIF encoding uses Matplotlib and Pillow, both in the project's Python requirements.

From the repository root, run the Lane C draft in Jupyter or execute it with nbconvert to regenerate and embed the GIF.

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/pytest-stage-c
.\.venv\Scripts\python.exe -m nbconvert --to notebook --execute notebooks/drafts/lane-c.ipynb --output stage-c-executed.ipynb --output-dir results
```
