# Orbit Propagation

## Declare conventions

For every state or result, identify:

- central body and gravitational parameter;
- origin and reference frame;
- meters versus kilometers and seconds versus nanoseconds;
- radians versus degrees;
- osculating versus mean elements;
- included and excluded perturbations.

Basilisk translational states such as `r_BN_N` and `v_BN_N` normally use SI
values in the inertial `N` frame. Confirm the payload documentation.

## Initialize an orbit

`orbitalMotion.ClassicElements` fields are `a`, `e`, `i`, `Omega`, `omega`, and
`f`; angles are radians. Convert them with `orbitalMotion.elem2rv(mu, elements)`.
Distances must match the units of `mu`. Standard Earth data uses m^3/s^2, so a
7,000 km semi-major axis is `elements.a = 7_000_000.0`, not `7_000`.

Avoid classical-element claims near singular cases: RAAN is undefined for an
equatorial orbit, and argument of periapsis is undefined for a circular orbit.
Use nonsingular elements or state-vector checks when the requested orbit is near
those conditions.

## Configure gravity

- Create the body's gravity object with `simIncludeGravBody.gravBodyFactory()`.
- Mark the body that the initial state is relative to with `isCentralBody = True`.
  Without it, a second body such as the Sun pulls on the spacecraft but not on the
  planet: over 100 km of false drift in three hours of a low orbit.
- Add the gravity bodies to the spacecraft through the factory.
- For spherical harmonics, use a Basilisk-supported coefficient file and the
  intended maximum degree. Record the filename and degree in outputs.
- Do not manually add a second copy of an acceleration already supplied by the
  configured gravity model.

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
  orbit at 400 km.

## Burn on time

- A run stops at the last step at or before its stop time. Before changing a velocity
  or writing a command, read the real time from `simulation.TotalSim.CurrentNanos`.

## Analyze point mass and J2

For a two-body point-mass model, useful numerical checks include bounded drift
in Keplerian specific energy and angular-momentum magnitude. These are
integration diagnostics after confirming the initial state.

For a prograde orbit under an axisymmetric J2 model, first-order secular theory
predicts

```text
dOmega/dt = -(3/2) n J2 (Re/p)^2 cos(i)
p = a(1-e^2)
```

Compare a fitted, unwrapped RAAN rate over multiple orbits with this estimate.
Do not call Keplerian specific-energy variation a numerical error in the J2
case: the two-body energy expression omits the J2 potential. The inertial
angular-momentum z-component is the relevant symmetry diagnostic for this
axisymmetric model.

Use `examples/orbit_propagation/scenario.py` as the maintained point-mass/J2
reference and preserve its documented claim boundaries when adapting it.

## Sources

- [Basilisk basic orbit scenario](https://avslab.github.io/basilisk/_modules/scenarioBasicOrbit.html)
- [Basilisk orbitalMotion utility](https://avslab.github.io/basilisk/Documentation/utilities/orbitalMotion.html)
- [SPICE interface](https://avslab.github.io/basilisk/Documentation/simulation/environment/spiceInterface/spiceInterface.html)
- [Basilisk gravity setup](https://avslab.github.io/basilisk/Documentation/utilities/simIncludeGravBody.html)
