# Verification

## Separate evidence levels

1. Process success: Python exited normally.
2. Structural evidence: expected tasks, modules, recorders, and connections are
   present before execution.
3. Data integrity: telemetry is finite, in time order, of the expected length, starts
   from the configured state, and covers the whole run.
4. Numerical behavior: conserved quantities, trends, event timing, or reference
   values satisfy justified tolerances.
5. Validation: comparison with authoritative theory, test data, or another
   validated implementation over a stated domain.

Do not describe a lower level as a higher one.

## Define useful checks

Give each check a stable name, actual and expected values, a tolerance, and units.
Choose the tolerance from the method's behavior, the approximation's error, or a
calibrated run with margin, not a round number.

Use absolute tolerances near zero and relative tolerances for well-scaled
nonzero values. For angles, account for wrapping. For secular trends, fit an
unwrapped history over a duration long enough to separate the trend from
periodic variation.

## Run verification

```bash
bsk verify scenario.py --json
bsk verify .bsk/runs/<run-id> --json
```

Exit code 0 means all declared checks passed, 1 means tool/scenario error, 2
means semantic verification is unsupported, and 3 means at least one check
failed.
