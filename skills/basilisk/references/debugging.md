# Debugging Basilisk Scenarios

Follow the paths that `bsk` returns to logs, metadata, telemetry, and checks.
Change one cause at a time and rerun the narrowest failing check.

## Classify before editing

- Environment/import failure: compare Python, Basilisk, and Basilisk Tools
  versions in `doctor` and run metadata.
- Python/API failure: use the final traceback frames and confirm the exact API
  against documentation for the installed Basilisk version.
- Structure/message failure: inspect process, task, module, priority, and
  connection records.
- Time/scheduling failure: trace seconds-to-nanoseconds conversion, task period,
  model order, recorder interval, stop time, and first/last sample times.
- Units/frame failure: trace every input and transformation from its source;
  check meters/kilometers, radians/degrees, body/inertial frames, and origin.
- Physics-configuration failure: confirm central body, gravity field, effectors,
  initial state, and that an acceleration is not included twice.
- Numerical/verification failure: inspect the actual value and tolerance before
  changing the integrator or loosening the threshold.

## Common traps

- A module or recorder created but never added to a task, or a message reader never
  subscribed to its producer. `bsk inspect` lists both.
- A recorder added after initialization or sampled on an unsuitable schedule.
- Wrapped angles fitted directly, creating a false discontinuity.
- A deprecated name that still works. It appears in the report's `warnings` as `will
  be removed`. For example, set a tank's place with `FuelTank.setR_TB_B()`; `r_TB_B`
  goes away after 2027-06-22.
