# Orbit Propagation

## Initialize an orbit

States such as `r_BN_N` and `v_BN_N` are in meters and seconds in the inertial `N`
frame. `orbitalMotion.ClassicElements` fields are `a`, `e`, `i`, `Omega`, `omega`, and
`f`; angles are radians. Convert them with `orbitalMotion.elem2rv(mu, elements)`.
Distances must match the units of `mu`: with Earth's m^3/s^2, a 7,000 km semi-major
axis is `elements.a = 7_000_000.0`.

RAAN is undefined for an equatorial orbit, and argument of periapsis for a circular
one. Near those, compare state vectors.

## Configure gravity

- Create the body's gravity object with `simIncludeGravBody.gravBodyFactory()`.
- Mark the body that the initial state is relative to with `isCentralBody = True`.
  Without it, a second body such as the Sun pulls on the spacecraft but not on the
  planet: over 100 km of false drift in three hours of a low orbit.
- Add the gravity bodies to the spacecraft through the factory.
- For spherical harmonics, use a Basilisk-supported coefficient file and the
  intended maximum degree. Record the filename and degree in outputs.
- A body with no `planetBodyInMsg` sits at the origin, so two without one pull from
  the same point.

## Choose the integrator and step

- Gravity alone is limited by the integrator, not by the planet's turning. The default,
  RK4, is off by 12 m after a day in a low orbit at a 20 s step, 0.5 m at 10 s, and
  over 2 km at 60 s. The error grows with the square of the time.
- `craft.setIntegrator(svIntegrators.svIntegratorRKF78(craft))` stays within 1 cm over
  that day at 20 s, and 10 cm at 60 s.
- Air, shadow, and commands are held over each step, so they need a shorter one
  whatever the integrator. Halve the step and compare.

## Put the planet at the origin

- SPICE messages are relative to the solar system barycenter by default. For an orbit
  about a planet, set `spiceObject.zeroBase = "Earth"` before initialization.
- Otherwise a model that runs before the spacecraft reads the planet's new position
  and the spacecraft's old one. Earth moves 300 km in a 10 s step, which made the air
  density at 400 km wrong by a factor of 50.
- When the planet must move, call `setExtrapolateScStateToStepMidpoint(True)` on the
  models that have it. It moves both to the same time.
- `groundLocation` needs `planetInMsg`, or its station never turns. It takes radians,
  and gives access only above `minimumElevation`, 10 degrees by default.

## Add drag

- `simSetPlanetEnvironment.exponentialAtmosphere(model, "earth")` fits air near the
  ground. At 400 km it is over 100 million times too thin, so drag vanishes. Set
  `baseDensity` and `scaleHeight` for the altitude flown, or use `msisAtmosphere`.
- Air stands still in the inertial frame unless `windVelInMsg` is connected.
  `zeroWindModel` turns it with the planet, which cuts drag by 12% in an equatorial
  orbit at 400 km. Do not call `setPlanetOmega_N([0, 0, rate])` on it: that replaces the
  true pole, 0.15 degrees off in 2026, with the inertial z axis. By default it takes the
  pole and rate from `planetPosInMsg`. A message with no `J20002Pfix_dot`, such as one
  written by hand, leaves the air still.
- For the air, `setExtrapolateScStateToStepMidpoint` depends on the flight:
  - Over whole near-circular orbits, leave it off. The drag is then only late, which
    evens out over each orbit. The setting moves the spacecraft along a straight line,
    which reads the air `(v h)^2 / (8 r)` too high: 0.4 km at a 20 s step. At 400 km that
    is 0.7% too little drag, day after day.
  - Over part of an orbit, such as a short attitude run, the lateness does not even out.
    Turn it on, and keep the step at 1 s or less.
  - In a very eccentric orbit, turn it on.
- `msisAtmosphere` measures altitude from a sphere, so at 400 km its air is over 20% too
  thick at 45 degrees of latitude and over 40% at the poles. Call
  `setPlanetPolarRadius(6356752.3)` and connect `planetPosInMsg`.
- It leaves out anomalous oxygen below 500 km. The density jumps there by up to 2%, most
  under a quiet Sun, so another tool's NRLMSISE-00 can differ slightly.

## Burn on time

- A run stops at the last step at or before its stop time. Before changing a velocity
  or writing a command, read the real time from `simulation.TotalSim.CurrentNanos`.

## Analyze point mass and J2

For a point mass, check that Keplerian specific energy and angular momentum hardly
drift.

For a prograde orbit under an axisymmetric J2 model, first-order secular theory
predicts

```text
dOmega/dt = -(3/2) n J2 (Re/p)^2 cos(i)
p = a(1-e^2)
```

Compare a fitted, unwrapped RAAN rate over multiple orbits with this estimate.
Keplerian energy omits the J2 potential, so its variation is not an error here. Check
the inertial z-component of angular momentum instead.

`examples/orbit_propagation/scenario.py` is the maintained reference.

## Sources

- [Basilisk basic orbit scenario](https://avslab.github.io/basilisk/_modules/scenarioBasicOrbit.html)
- [Basilisk orbitalMotion utility](https://avslab.github.io/basilisk/Documentation/utilities/orbitalMotion.html)
- [SPICE interface](https://avslab.github.io/basilisk/Documentation/simulation/environment/spiceInterface/spiceInterface.html)
- [Air density](https://avslab.github.io/basilisk/Documentation/simulation/environment/MsisAtmosphere/msisAtmosphere.html)
- [Basilisk gravity setup](https://avslab.github.io/basilisk/Documentation/utilities/simIncludeGravBody.html)
