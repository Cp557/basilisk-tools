# Scenario Development

## Develop from a known-good pattern

1. Keep the official example's process/task/module/message pattern and change only
   the configuration relevant to the task.
2. Put configuration in explicit values or a small dataclass. Include units in
   names where practical and document frames separately.
3. Keep `prepare()` or equivalent configuration separate from `run()` when the
   scenario needs pre-execution inspection.
4. Protect direct execution with `if __name__ == "__main__"` so importing an
   instrumented scenario does not start the simulation.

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

Use the real class, field, and message names from the installed release's
documentation. Do not treat this lifecycle sketch as an API catalog.

## Optional Basilisk Tools contract

Instrument only scenarios that benefit from structured inspection and semantic
verification. Define a top-level `basilisk_tools_scenario()` returning:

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

Inspection reports configured structure and explicitly declared metadata. It
does not recover orbital elements or other numeric inputs unless the scenario
exposes them through the contract; use telemetry and declared checks for that
evidence.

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

To vary inputs at random instead, use Basilisk's own `MonteCarlo.Controller`.

## Sources

- [Basilisk examples index](https://avslab.github.io/basilisk/examples/index.html)
- [Learning Basilisk](https://avslab.github.io/basilisk/Learn.html)
- [Monte Carlo controller](https://avslab.github.io/basilisk/Documentation/utilities/MonteCarlo/Controller.html)
