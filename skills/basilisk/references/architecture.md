# Basilisk Architecture

## Mental model

```text
SimBaseClass
└── process
    └── task (period and priority)
        └── model/module (priority and execution order)
            ├── input message readers
            └── output messages
```

- A process groups scheduled tasks.
- A task calls its models at a fixed period. Convert seconds with
  `macros.sec2nano()` rather than hand-writing nanosecond constants.
- Higher explicit priorities execute before lower priorities. When priorities
  are equal or left at `-1`, preserve a deliberate creation/addition order and
  confirm it through inspection.
- Modules exchange typed messages. Connect a consumer input with
  `consumer.someInMsg.subscribeTo(producer.someOutMsg)` using the pattern shown
  by the module documentation or an official example.
- Add all models, connect messages, set initial state, and attach recorders
  before calling `InitializeSimulation()`.

## Inspect structure

```bash
bsk inspect scenario.py --json
```

This runs any script up to its first `ExecuteSimulation()` and reports what it built.
Run it before a long simulation, and after a script fails to initialize. Check:

- `unscheduled_modules`: created but on no task. An effector here never reads its
  command, and a recorder stays empty. Modules that another one runs are fine here.
- `execution_order`: each producer comes before its consumers, and effectors come
  before the spacecraft.
- `unlinked_inputs`: a diagnostic, not automatically an error, because many are
  optional. An unlinked `sunEclipseInMsg`, for example, means no shadow. Check the
  module's official documentation before connecting one.
- `stop_time_s` and each `task_period_s`: seconds passed as nanoseconds look tiny.

Read the report's `limitations`: it does not show what the script changes or runs
later, nor any numeric input, unit, or frame.

## Sources

- [Basilisk process and task creation](https://avslab.github.io/basilisk/Learn/bskPrinciples/bskPrinciples-1.html)
- [Adding Basilisk modules](https://avslab.github.io/basilisk/Learn/bskPrinciples/bskPrinciples-2.html)
- [SimulationBaseClass API](https://avslab.github.io/basilisk/Documentation/utilities/SimulationBaseClass.html)
