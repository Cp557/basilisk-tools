# Sensors, Power, Heat, Data, Momentum Dumping, Formation Control, and MuJoCo

Traps checked on Basilisk 2.13.0. All of them run without an error.

## Sensor noise

- Every module starts with the same `RNGSeed`, so two sensors of one kind make
  identical noise. So do a star tracker and a magnetometer. Give each its own seed
  before initialization.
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

## Heat

For `sensorThermal`:

- Sunlight is that of 1 au, wherever the plate is. Elsewhere, divide
  `sensorAbsorptivity` by the square of the distance in au.
- It radiates from one face, `sensorArea`. For a plate with two bare faces, double the
  area and halve the absorptivity. The planet's heat and reflected light are left out.
- A step longer than `m c / (2 e s A T^3)` makes the temperature swing, and a much
  longer one takes it to minus infinity, without an error. The symbols are mass,
  specific heat, emissivity, the Stefan-Boltzmann constant, area, and kelvin.

## Data storage and downlink

- Rates are bits/s, positive into storage. A transmitter needs a negative
  `nodeBaudRate`, and a negative `packetSize`: with a positive one it goes on sending
  after the store is empty.
- `partitionedStorageUnit` drops what comes from an instrument without a
  `nodeDataName`. `currentNetBaud` still counts it, and what a full store turns away,
  so read `storageLevel`.
- `spaceToGroundTransmitter` sends at its full rate while any station has access,
  however weak the link. `downlinkHandling` uses a link budget.

## Star tracker filter

For `inertialUKF`:

- It loses the attitude each time the spacecraft passes half a turn from the inertial
  axes: in one slow turn, by over a radian. Send it each reading in the MRP set (the
  attitude or its shadow) that is nearer the filter's `state`.
- Between tracker readings it turns only by the gyro packets in `gyrBuffInMsg`, which
  no Basilisk module writes. Without them its rate reads zero there.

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
- [Sensor thermal](https://avslab.github.io/basilisk/Documentation/simulation/thermal/sensorThermal/sensorThermal.html)
- [Space to ground transmitter](https://avslab.github.io/basilisk/Documentation/simulation/onboardDataHandling/spaceToGroundTransmitter/spaceToGroundTransmitter.html)
- [Inertial UKF](https://avslab.github.io/basilisk/Documentation/fswAlgorithms/attDetermination/InertialUKF/inertialUKF.html)
- [Thruster momentum management](https://avslab.github.io/basilisk/Documentation/fswAlgorithms/attControl/thrMomentumManagement/thrMomentumManagement.html)
- [Mean orbit element feedback](https://avslab.github.io/basilisk/Documentation/fswAlgorithms/formationFlying/meanOEFeedback/meanOEFeedback.html)
- [MuJoCo in Basilisk](https://avslab.github.io/basilisk/Learn/makingModules/advancedTopics/mujocoDynObject.html)
- [MuJoCo XML reference](https://mujoco.readthedocs.io/en/stable/XMLreference.html)
