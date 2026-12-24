# Attitude Dynamics

Traps in turning, reaction wheels, magnetic torque bars, thrusters, and joined
spacecraft. Checked on Basilisk 2.12.2; most fail silently.

## Schedule effectors

- Add every effector twice: to the spacecraft (`addStateEffector` or
  `addDynamicEffector`) and to a task. Off the task, it never reads its command.
- Give effectors a higher priority than the spacecraft. Behind it, each command
  acts one step late.
- Keep a Python reference to every effector until the run ends. The spacecraft
  does not own it: a dropped effector crashes the run or loses its force.
- Input messages are held for the whole task step, so a model that depends on
  one, such as a magnetic field, converges only in proportion to the step.

## Reaction wheels

- `BalancedWheels` and `JitterSimple` add no mass or inertia to the spacecraft.
  Put both in the hub, including each rotor's `Js` about its spin axis.
  `JitterFullyCoupled` adds them itself.
- `Omega` is relative to the hub. A wheel's inertial momentum about its axis is
  `Js * (Omega + gsHat_B @ omega_BN_B)`.
- `RWArrayConfigMsgPayload.GsMatrix_B` lists one whole axis after another.
  `MTBArrayConfigMsgPayload.GtMatrix_B` is row-major: all x components first.
  With axes as rows of `axes`, use `axes.ravel()` and `axes.T.ravel()`.

## Magnetic torque bars

- `magneticFieldWMM` uses 2019 unless `epochDateFractionalYear` or an epoch
  message is set, even with 2025 coefficients.
- Its degree comes from the `.COF` file: 12 in `WMM2025.COF`, higher if the file
  has more. A file can also hold another model's coefficients.
- `magneticFieldCenteredDipole` can differ from it by over 10% in low orbit.

## Thrusters

- An on-time that ends on a step's edge can push for a sixth of a step too long
  under RK4; one that ends inside a step is rounded to the integrator's stages.
  For exact impulse, command one step's on-time every step, then zero.
- Pass the current time to `write(payload, time_ns)`. The pulse starts at that
  time, and a second command with the same time is ignored.

## Joined spacecraft

For `constraintDynamicEffector`:

- Call `first.syncDynamicsIntegration(second)`. Without it, the pair does not
  conserve momentum.
- `K_a` multiplies an MRP, a quarter of a small angle: for a stiffness in N m/rad,
  set `K_a` to four times it, and `C_a` to four times the damping.
- `effectorStatusInMsg` set to 0 stops the output message, not the joint.
- A step too long for the joint's stiffness or damping ends in NaN.

## Control and attitude

- `mrpFeedback` also acts on an MRP: near the target its torque is `-K/4` per
  radian, and its integral torque is `-P * Ki * K` times the integral of the MRP.
- Recorded MRPs jump to their shadow set past 180 degrees. Compare attitudes by
  the angle of `C1 @ C2.T`, never by subtracting MRPs.

## Compare with another tool

1. Match inputs first: field coefficients, degree, and epoch; wheel inertia
   convention; solar flux at 1 au (1368 W/m^2 in `facetSRPDynamicEffector`, 1361
   in `radiationPressure`).
2. Halve Basilisk's step. If the gap halves too, the step causes it; if the gap
   stays, the models differ.
3. Keep open-loop spans short, or restart from a shared state. In a magnetic
   field, fixed dipoles make a small attitude difference grow.

## Sources

- [Reaction wheels](https://avslab.github.io/basilisk/Documentation/simulation/dynamics/reactionWheels/reactionWheelStateEffector.html)
- [Constraint effector](https://avslab.github.io/basilisk/Documentation/simulation/dynamics/constraintEffector/constraintDynamicEffector.html)
- [World Magnetic Model](https://avslab.github.io/basilisk/Documentation/simulation/environment/magneticFieldWMM/magneticFieldWMM.html)
- [MRP feedback](https://avslab.github.io/basilisk/Documentation/fswAlgorithms/attControl/mrpFeedback/mrpFeedback.html)
