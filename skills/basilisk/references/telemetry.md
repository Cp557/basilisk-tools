# Telemetry

## Record a message

Create the recorder from the producer message and add it to a task before
initialization:

```python
sample_ns = macros.sec2nano(sample_interval_s)
recorder = model.someOutMsg.recorder(sample_ns)
simulation.AddModelToTask(task_name, recorder)
```

- A zero/default recorder interval samples on each recorder task update.
- Choose a sampling interval that resolves the behavior being measured without
  embedding a large history in JSON output.
- Run the recorder after its producer. `bsk inspect` shows the order, and names a
  recorder that is on no task and so stays empty.
- An environment model that runs before the spacecraft, as its forces need, records what
  the spacecraft met one step before the time stamp, or half a step with
  `setExtrapolateScStateToStepMidpoint(True)`. To time an event such as entry into
  shadow, record a second copy of the model that runs after the spacecraft.
- Convert `recorder.times()` from nanoseconds with `macros.NANO2SEC`.
- `message.read()` returns a live view, not a copy. Copy its values before
  stepping on or before the simulation goes out of scope.
- Read payload fields using the exact names in that message's documentation.

## Give data engineering meaning

For every exported column record its units, frame, time basis, and source
message or derivation. Do not infer these from a CSV header alone. Prefer CSV
for histories and compact JSON for configuration, metrics, checks, and artifact
paths.

Derived quantities such as classical orbital elements are not message payloads.
Label the source state, gravitational parameter, algorithm, units, and any
singularities or wrapping applied during derivation.

## Sources

- [Basilisk messaging and Recorder API](https://avslab.github.io/basilisk/Documentation/architecture/messaging/messaging.html)
- [Basilisk basic orbit recorder example](https://avslab.github.io/basilisk/_modules/scenarioBasicOrbit.html)
