# Basilisk Tools Technical Reference

This file records the contracts and invariants a coding agent needs to change
the repository safely. Update it in the same change as the code, and keep it
short. Public usage belongs in `README.md` and `docs/`.

## Product boundary

- The skill teaches Basilisk workflows and engineering checks.
- The CLI provides environment, execution, structure, and verification data.
- Basilisk remains the source of simulation behavior and numerical results.
- The project does not wrap individual Basilisk modules.
- Scenario files are trusted local Python executed in child processes.

## Names and versions

- Distribution: `basilisk-tools`
- Import package: `basilisk_tools`
- CLI: `bsk`
- Upstream Basilisk distribution: `bsk==2.13.0`
- Python target: 3.11 or newer
- JSON schema: `schema_version: 1`

Keep the project names distinct from the upstream `bsk` package.

## CLI contracts

```bash
bsk doctor [--json]
bsk run <scenario.py> [--timeout 300] [--runs-dir .bsk/runs] [--json]
bsk inspect <scenario.py> [--timeout 30] [--json]
bsk verify <scenario-or-run> [--timeout 300] [--output-dir .bsk/verifications] [--json]
bsk batch <scenario.py> [--case NAME]... [--against values.json] [--tolerance 0]
    [--jobs N] [--timeout 300] [--output-dir .bsk/batches] [--json]
```

Human output and JSON are two presentations of the same result. Scenario stdout
and stderr belong in log files, never in CLI JSON.

### `doctor`

Reports Python, Basilisk, Basilisk Tools, runtime dependencies, development
dependencies, and actionable errors. An unhealthy environment exits 1.

### `run`

Resolves and hashes a Python file, then launches it with the current interpreter
through `basilisk_tools.worker`. The worker uses normal script globals and adds
the scenario directory to the import path. The caller's working directory is
preserved.

The parent captures logs, reads a private worker outcome, registers scenario
artifacts, and writes the public result. It stops the child process group on a
timeout or interruption.

`warnings` lists each distinct warning that Basilisk printed, deprecations
included. `verify` and `batch` report it too.

Exit codes:

- 0: success
- positive scenario code or 1: failure
- 124: timeout
- 130: interruption

### `inspect`

Reads any script. A child process collects processes, tasks, modules, execution
order, connections, and unlinked inputs from `SimBaseClass.GetMessageConnectionGraph`.
`unscheduled_modules` lists the live Python modules that no task updates.

`traps` lists the known mistakes in that structure, as a check's name and a message
with the fix. They do not change the exit code.

- A check in `basilisk_tools.traps` reads a `Structure` and yields messages. It must be
  true wherever it speaks, so it stays silent when unsure: a false alarm is worse than
  a missed trap. Add it to `CHECKS`.
- Prove it in `tests/test_traps.py`: fly the mistake, show the harm, and show that the
  fixed version is not named. Then run `bsk inspect` over Basilisk's own examples and
  check by hand each trap that it names.

What `inspect` reads:

- With `basilisk_tools_scenario()`: reads each configured case. Telemetry units and
  frames come from the contract; they are not inferred.
- Without it: `basilisk_tools.capture` runs the script as `__main__` and stops it at
  its first `ExecuteSimulation()`. The script's work before that point is done for
  real. The one case has `stop_time_s` in its `metadata`.
- A Monte Carlo is replaced by one build of its simulation, with its seeds but not its
  other dispersions, because Basilisk would delete the last campaign's archive first.
- A script that fails before its first run exits 1, with a case for each simulation it
  had built. One that never runs a simulation, or starts another process, exits 2.

`limitations` says what the report cannot tell. Human output prints it as notes.

### `verify`

Runs an instrumented scenario's verification callback in a child process, or
loads a saved `verification.json`. It also accepts a run directory or
`result.json` that registers a `verification` artifact.

### `batch`

Runs the cases that a scenario's top-level `basilisk_tools_batch()` names, each in
its own child process, `--jobs` at a time. `--timeout` applies to each case. The
report holds each case's values, time, error, and `warnings`. `values.json` in the
batch directory holds only the values, to keep for a later `--against`.

`changes` lists each value that differs from the saved file, and is null without
`--against`. An array counts as one value, compared on its largest entry. A case
that was not selected or that failed is not compared. NaN and infinity are errors.

For `inspect`, `verify`, and `batch`, exit 0 means success, 1 means tool or
scenario error, 2 means unsupported, and 3 means a check failed or a value changed.
These three load scenarios only in `basilisk_tools.tool_worker`, launched through
`basilisk_tools.child`.

## Result models

`basilisk_tools.results` defines:

- `RunStatus`: `success`, `failure`, `timeout`, or `interrupted`
- `RunMetadata`: scenario hash, start time, and runtime versions
- `RunResult`: status, elapsed time, exit code, artifacts, warnings, and optional
  error
- `ErrorSummary`: error type and message

Every serialized result contains `schema_version: 1`.

## Scenario support

Any trusted Python file works with `bsk run` and `bsk inspect`. Verification, declared
telemetry, and inspecting several cases need an instrumented scenario.

An instrumented file exports `basilisk_tools_scenario()`, which returns:

```python
InstrumentedScenario(
    name="scenario_name",
    description="What the scenario demonstrates.",
    build_cases=build_cases,
    verify=verify,
)
```

`build_cases()` returns configured but uninitialized `ScenarioCase` objects.
Each case contains a Basilisk simulation, explicit `TelemetrySpec` values, and
metadata. `verify(output_dir)` returns a `VerificationReport` containing checks,
metrics, and artifact paths.

Contract types live in `basilisk_tools.instrumentation`. Keep this boundary
limited to data and callbacks required by the reference scenario.

`basilisk_tools_batch()` is separate and needs neither class. It returns a
dictionary from case name to a function that runs the case and returns a
dictionary of numbers or arrays.

## Artifacts

Runs default to:

```text
.bsk/runs/<run-id>/
├── result.json
├── metadata.json
├── stdout.log
├── stderr.log
└── artifacts/
```

Every launch creates the four top-level files and artifact directory. Scenario
artifacts are optional. Paths in `result.json` are absolute; large telemetry is
referenced rather than embedded.

Instrumented scenarios use `registered_output_directory()` and
`register_artifacts()` from `basilisk_tools.artifacts` to write into an active
run. Do not record the complete process environment because it may contain
secrets.

## Reference orbit scenario

`examples/orbit_propagation/scenario.py` propagates the same spacecraft with
point-mass and degree-2 J2 Earth gravity.

Default configuration:

| Quantity | Value |
| --- | ---: |
| Semi-major axis | 7,000,000 m |
| Eccentricity | 0.01 |
| Inclination | 55 degrees |
| RAAN | 40 degrees |
| Argument of periapsis | 30 degrees |
| True anomaly | 0 degrees |
| Duration | 18,000 s |
| Integration step | 10 s |
| Sample interval | 60 s |

Position and velocity use SI units in the Earth-centered inertial N frame. The
model excludes drag, third-body gravity, and radiation pressure. J2 uses
Basilisk's versioned `GGM03S-J2-only.txt` support file at degree 2.

The scenario checks:

- finite, ordered telemetry and recorded initial state;
- initial classical elements;
- point-mass Keplerian-energy, angular-momentum, and RAAN drift;
- J2 RAAN rate against first-order secular theory;
- J2 inertial angular-momentum-z drift.

Keplerian energy omits the J2 potential, so it is not a J2 conservation check.
Detailed tolerances, calibrated results, and claim boundaries are in
`docs/orbit-results.md`.

Direct outputs default to `.bsk/examples/orbit_propagation/`. Under `bsk run`,
registered telemetry, verification reports, comparison data, and plots are
redirected into the run directory.

## Vizard

`examples/orbit_propagation/vizard.py` records both gravity cases with
Basilisk's `vizSupport` and registers `point_mass_vizard` and `j2_vizard`
playback files. Vizard is a separate desktop application and is not required
for simulation or numerical verification. V1 supports offline playback,
not live streaming.

## Skill

`skills/basilisk/` is the canonical skill. Its entry point routes agents to seven
focused references. Installation links or copies this directory to:

- Codex: `.agents/skills/basilisk`
- Claude Code: `.claude/skills/basilisk`

`tests/test_*_lessons.py` rerun the skill's claims on the installed Basilisk. Update
them with the references.

See `docs/skill-installation.md`. Validate skill changes with the Agent Skills
quick validator and `tests/test_skill.py`.

## Verification commands

Nothing runs on GitHub. Run every command here, on Python 3.11, before merging:

```bash
uv sync --locked --all-groups
uv run ruff check .
uv run ruff format --check .
BSK_SUPPORT_DATA_CACHE=.bsk/support-data uv run pytest
uv build
```

Tests require at least 90% statement coverage. The cache keeps Basilisk's support data
between runs, because GitHub sometimes refuses the download.
