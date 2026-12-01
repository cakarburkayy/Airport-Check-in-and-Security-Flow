# Event Graph – Tandem queue: Check-in → Security

Notebook Section 3 displays [the Event Graph](event_graph.png). Its [Graphviz source](event_graph.dot) reuses the team drawing from `origin/lane-c/design`. Run the following from the repository root to regenerate the PNG.

```powershell
dot -Tpng -Gdpi=170 docs/event_graph/event_graph.dot -o docs/event_graph/event_graph.png
```

## State variables

| Variable | Meaning | Initial value |
|---|---|---|
| `Qc` | Number of passengers in the check-in queue | 0 |
| `Sc` | Number of idle check-in desks | `N_DESKS` (5) |
| `Qs` | Number of passengers in the security queue | 0 |
| `Ss` | Number of idle security scanners | `N_SCANNERS` (3) |

The busy counts are `Bc = N_DESKS - Sc` and `Bs = N_SCANNERS - Ss`. The terminal accepts passengers before the admission horizon `H = OPEN_TIME`.

## Delays

- `tA` ~ Exponential(mean 1.5 min) – interarrival time
- `tC` ~ Exponential(mean 4 min) – check-in service time
- `tS` ~ Exponential(mean 5 min) – security service time

## Events and state changes

| Event | State change | Passenger event log |
|---|---|---|
| `Run` | `Qc=0, Sc=N_DESKS, Qs=0, Ss=N_SCANNERS` | — |
| `CloseAdmissions` | Ends admissions at `H` | — |
| `Arrival` | `Qc = Qc + 1` | `ARRIVAL` |
| `StartCheckin` | `Qc = Qc - 1, Sc = Sc - 1` | `START_CHECKIN` |
| `EndCheckin` | `Sc = Sc + 1, Qs = Qs + 1` | `END_CHECKIN` |
| `StartSecurity` | `Qs = Qs - 1, Ss = Ss - 1` | `START_SECURITY` |
| `EndSecurity` (= `Departure`) | `Ss = Ss + 1` | `DEPARTURE` |

## Edges (arrows)

| Source → Target | Delay | Condition |
|---|---|---|
| `Run` → `CloseAdmissions` | `H` | Always |
| `Run` → `Arrival` | `tA` | `tA < H` |
| `Arrival` → `Arrival` | `tA` | `t + tA < H` |
| `Arrival` → `StartCheckin` | 0 | [Sc > 0] |
| `StartCheckin` → `EndCheckin` | `tC` | – |
| `EndCheckin` → `StartCheckin` | 0 | [Qc > 0] |
| `EndCheckin` → `StartSecurity` | 0 | [Ss > 0] |
| `StartSecurity` → `EndSecurity` | `tS` | – |
| `EndSecurity` → `StartSecurity` | 0 | [Qs > 0] |

The admission check uses the proposed arrival time. It therefore rejects a proposed arrival exactly at `H`. A service start at zero delay takes the passenger at the head of the corresponding FIFO queue. SimPy resource releases and queued requests implement both return edges.

With the normal uncapped model, the run ends when admissions have closed and both queues and service stations are empty. If the terminal is already empty at `H`, closure triggers termination. Otherwise the final departure triggers it. The closure and termination controls are outside the passenger event log.
