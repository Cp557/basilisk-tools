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
Run it before a long simulation, and after a script fails to initialize. Read:

- `traps`: known mistakes that it can see, each with its fix. It stays silent when
  unsure, so an empty list proves nothing. Fix each one or say why it is meant.
- `execution_order`: each producer should come before its consumers.
- `unlinked_inputs` and `unscheduled_modules`: often fine. Many inputs are optional,
  and one module can run another. Check the module's documentation.
- `limitations`: what the report cannot tell. It shows no numeric input, unit, or
  frame, nor anything the script changes or runs later.

## Sources

- [Basilisk process and task creation](https://avslab.github.io/basilisk/Learn/bskPrinciples/bskPrinciples-1.html)
- [Adding Basilisk modules](https://avslab.github.io/basilisk/Learn/bskPrinciples/bskPrinciples-2.html)
- [SimulationBaseClass API](https://avslab.github.io/basilisk/Documentation/utilities/SimulationBaseClass.html)
