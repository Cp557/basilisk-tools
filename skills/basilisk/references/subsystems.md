# Sensors, Power, Momentum Dumping, Formation Control, and MuJoCo

Traps checked on Basilisk 2.13.0. All of them run without an error.

## Sensor noise

- Every module starts with the same `RNGSeed`, so two sensors of one kind make
  identical noise. Give each its own seed before initialization.
- `simpleNav` noise is a random walk: `PMatrix` is the size of each step's jump, not
  of the error, which grows with the square root of the number of steps. A shorter
  task period makes it larger. Set `walkBounds`, whose default of 0 means no bound.
- `starTracker`, `imuSensor`, and `coarseSunSensor` make independent noise of the size
  given, unless their propagation matrix is set.

## Power

- Power is positive into the battery. A `simplePowerSink` with a positive
  `nodePowerOut` charges it.
- `simpleBattery` counts in joules (W s), not W h, and starts empty unless
  `storedCharge_Init` is set. At zero charge the loads keep running: check
  `storageLevel`.
- `simpleSolarPanel` makes full power in shadow unless `sunEclipseInMsg` is connected.
- `ReactionWheelPower` charges braking as a cost. Set `mechToElecEfficiency` to
  recover power from it.

## Momentum dumping

- `thrMomentumManagement` decides once, at its first update after a reset. If the wheels
  are below `hs_min` then, it never dumps. Call its `Reset(time_ns)` for each new dump.

## Formation control

- The first entry of `meanOEFeedback.targetDiffOeMean` is the difference in semi-major
  axis divided by the chief's semi-major axis, not meters.

## MuJoCo scenes

- Shapes of separate bodies collide. Two that overlap or touch push each other away
  from the first step. For shapes that only show or weigh something, set
  `contype="0" conaffinity="0"`.
- Without `mass` or `density`, a shape has the density of water: 1000 kg/m^3. A box's
  `size` holds half its lengths. Read the mass from the scene before trusting it.
- Angles in the XML are degrees unless `<compiler angle="radian"/>` is set.
- `MJScene` ignores gravity in the XML. Add `NBodyGravity` to the scene.
- Set a body's position or velocity after `InitializeSimulation()`; before it is an error.

## Sources

- [Simple navigation](https://avslab.github.io/basilisk/Documentation/simulation/navigation/simpleNav/simpleNav.html)
- [Simple battery](https://avslab.github.io/basilisk/Documentation/simulation/power/simpleBattery/simpleBattery.html)
- [Thruster momentum management](https://avslab.github.io/basilisk/Documentation/fswAlgorithms/attControl/thrMomentumManagement/thrMomentumManagement.html)
- [Mean orbit element feedback](https://avslab.github.io/basilisk/Documentation/fswAlgorithms/formationFlying/meanOEFeedback/meanOEFeedback.html)
- [MuJoCo in Basilisk](https://avslab.github.io/basilisk/Learn/makingModules/advancedTopics/mujocoDynObject.html)
- [MuJoCo XML reference](https://mujoco.readthedocs.io/en/stable/XMLreference.html)
