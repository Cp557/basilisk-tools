# Scenario Development

## Minimal lifecycle

```python
simulation = SimulationBaseClass.SimBaseClass()
process = simulation.CreateNewProcess("dynamicsProcess")
task = simulation.CreateNewTask("dynamicsTask", macros.sec2nano(time_step_s))
process.addTask(task)

model = some_module.SomeModel()
model.ModelTag = "descriptiveModel"
simulation.AddModelToTask("dynamicsTask", model)

# Configure state, connect messages, and add recorders here.

simulation.InitializeSimulation()
simulation.ConfigureStopTime(macros.sec2nano(duration_s))
simulation.ExecuteSimulation()
```

Protect direct execution with `if __name__ == "__main__"`, so that importing the file
does not start the simulation.

## When a script fails

- Follow the paths that `bsk` returns to the logs, and rerun `bsk inspect`: it shows
  what the script had built before the error.
- A deprecated name still works. It appears in the report's `warnings` as `will be
  removed`. For example, set a tank's place with `FuelTank.setR_TB_B()`; `r_TB_B`
  goes away after 2027-06-22.
- Python aborts with `PyThreadState_Get: the function must be called with the GIL held`
  when a loop goes straight over a Basilisk vector, in some import orders. Loop over
  `list(craft.gravField.gravBodies)`, not over `craft.gravField.gravBodies`.

## Optional Basilisk Tools contract

Instrument only scenarios that need declared checks, or several cases inspected.
Define a top-level `basilisk_tools_scenario()` returning:

```python
InstrumentedScenario(
    name="scenario_name",
    description="What the scenario demonstrates.",
    build_cases=build_cases,  # configures but does not execute
    verify=verify,  # writes artifacts and returns VerificationReport
)
```

Each `ScenarioCase` contains a configured `SimBaseClass`, explicit
`TelemetrySpec` values, and concise metadata. Each `VerificationCheck` records
its actual value, expected value, tolerance, and units. Use
`registered_output_directory()` and `register_artifacts()` so normal `bsk run`
executions preserve generated files.

See `examples/orbit_propagation/scenario.py` for the maintained contract rather
than copying a second template into the skill.

## Run many cases

Declare a top-level `basilisk_tools_batch()` that names each case. It needs no
other contract. A case runs one simulation and returns named numbers or arrays:

```python
def basilisk_tools_batch():
    return {"low": partial(fly, 400e3), "high": partial(fly, 800e3)}
```

`bsk batch scenario.py` runs the cases in parallel, each in its own process, and
gives the same numbers as one at a time. Keep the `values.json` it returns, then
pass it after a change:

```bash
bsk batch scenario.py --against saved.json --json
```

- Exit code 1 means a case failed or crashed; the others still finish. A case that
  Basilisk warned about still passes: read its `warnings`.
- Exit code 3 means a value changed; `changes` lists the saved and new values.
- `--tolerance` accepts a relative change, measured on an array's largest entry.
  The default accepts none; another processor or Basilisk version may need some.
- `--case NAME` runs one case.
- Return quantities that matter, not round-off such as an energy drift.
- Write a case's files to `registered_output_directory()`, which differs per case.

With your own `multiprocessing` code, catch Basilisk's errors inside the worker and
return them as text. A `BasiliskError` cannot be pickled, so the parent gets a
pickling error in its place.

## Vary inputs at random

Use Basilisk's own `MonteCarlo.Controller`:

- Call `InitializeSimulation()` in the execution function, not in the creation
  function. Dispersions are applied between the two, so an earlier call leaves initial
  states undispersed without a warning.
- `executeSimulations()` returns the numbers of the failed runs and does not raise.
  Check that the list is empty.
- Define the creation and execution functions at the top level of the script. Others
  cannot reach a worker process, so every run fails.
- Sensor noise is the same in every run unless `setShouldDisperseSeeds(True)` is called.
- In a dispersion's path, `TaskModels[i]` counts in the order added, which can differ
  from the execution order that `bsk inspect` shows.
- `executeSimulations()` deletes what is in the archive directory first.

## Sources

- [Basilisk examples index](https://avslab.github.io/basilisk/examples/index.html)
- [Learning Basilisk](https://avslab.github.io/basilisk/Learn.html)
- [Monte Carlo controller](https://avslab.github.io/basilisk/Documentation/utilities/MonteCarlo/Controller.html)
