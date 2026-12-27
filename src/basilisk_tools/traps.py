"""Point out known Basilisk traps in the structure a script has built.

Each check stays silent when it is unsure, and `tests/test_traps.py` proves on
Basilisk what it claims.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import product
from typing import Any

import numpy as np

GROUND_AIR_CEILING_M = 200e3
GROUND_AIR_SCALE_HEIGHT_M = 10e3
GROUND_AIR_DENSITY = 0.1  # kg/m^3
EARTH_EQUATOR_M, EARTH_POLE_M = 6_378_136.6, 6_356_752.3
ROUND_EARTH_ERROR_M = 2e3
WIND_RATE_ERROR = 1e-3
EFFECTORS = {"DynamicEffector", "StateEffector"}
EPHEMERIDES = ("SpiceInterface", "PlanetEphemeris")
TRANSMITTERS = ("SimpleTransmitter", "SpaceToGroundTransmitter")
SUN_CENTERED = {"ssb", "sun", ""}
NOISE_SIZES = {
    "CoarseSunSensor": ("senNoiseStd",),
    "ImuSensor": ("PMatrixAccel", "PMatrixGyro"),
    "Magnetometer": ("senNoiseStd",),
    "PlanetNav": ("PMatrix",),
    "SimpleNav": ("PMatrix",),
    "SimpleVoltEstimator": ("PMatrix",),
    "StarTracker": ("PMatrix",),
    "TempMeasurement": ("senNoiseStd",),
}
SAME_DRAWS = {"Magnetometer": "StarTracker", "TempMeasurement": "CoarseSunSensor"}
"""Kinds that turn one seed into the same numbers as another kind."""


def class_names(item: Any) -> set[str]:
    """Name an object's class and bases.

    Each Basilisk module wraps its own copy of a base class, so isinstance fails.
    """
    return {base.__name__ for base in type(item).__mro__}


@dataclass(frozen=True)
class Module:
    """A scheduled module, its place in the execution order, and its graph record."""

    place: int
    item: Any
    record: dict[str, Any]

    @property
    def kind(self) -> str:
        return type(self.item).__name__

    @property
    def name(self) -> str:
        return self.record["tag"] or f"the {self.kind}"

    def is_unlinked(self, input_name: str) -> bool:
        return any(
            item["name"] == input_name and not item["isLinked"]
            for item in self.record["inputs"]
        )


@dataclass(frozen=True)
class Campaign:
    """How a Monte Carlo treats the simulation it builds."""

    disperses_built: bool
    """It disperses a simulation that is already initialized."""
    disperses_noise: bool


@dataclass(frozen=True)
class Structure:
    """What the checks read."""

    modules: list[Module]
    links: list[tuple[Module, Module]]
    """Each producer and the module that reads it."""
    unresolved_inputs: list[dict[str, Any]]
    unscheduled: list[Any]
    stop_time_s: float
    campaign: Campaign | None = None

    def of_kind(self, *kinds: str) -> list[Module]:
        return [module for module in self.modules if module.kind in kinds]

    def effectors(self) -> list[Module]:
        return [
            module for module in self.modules if EFFECTORS & class_names(module.item)
        ]

    def producers(self, reader: Module) -> list[Module]:
        return [producer for producer, other in self.links if other is reader]


def find_traps(structure: Structure) -> list[dict[str, str]]:
    """Run every check, and describe each trap once."""
    return [
        {"trap": check.__name__, "message": message}
        for check in CHECKS
        for message in dict.fromkeys(check(structure))
    ]


def _bodies(craft: Module) -> list[Any]:
    # A loop straight over a Basilisk vector can abort Python; list() cannot.
    return list(craft.item.gravField.gravBodies)


def _central_body(craft: Module) -> Any | None:
    """Return the planet that a spacecraft orbits, and None for the Sun."""
    for body in _bodies(craft):
        if body.isCentralBody and not _is_named(body, "sun"):
            return body
    return None


def _orbit(craft: Module) -> Any | None:
    """Return the starting elements of an orbit about a planet, if they are set."""
    from Basilisk.utilities import orbitalMotion

    if craft.kind != "Spacecraft":
        return None
    planet, bodies = _central_body(craft), _bodies(craft)
    if len(bodies) == 1 and not bodies[0].planetBodyInMsg.isLinked():
        planet = bodies[0]  # Alone at the origin, it is central without being marked.
    if (
        planet is None
        or _is_named(planet, "sun")
        or not np.any(craft.item.hub.r_CN_NInit)
    ):
        return None
    hub = craft.item.hub
    return orbitalMotion.rv2elem(
        planet.mu, np.ravel(hub.r_CN_NInit), np.ravel(hub.v_CN_NInit)
    )


def _is_named(body: Any, name: str) -> bool:
    return body.planetName.lower().startswith(name.lower())


# Schedule


def stops_within_a_step(structure: Structure) -> Iterator[str]:
    steps = [module.record["taskPeriod"] for module in structure.modules]
    if steps and 0 < structure.stop_time_s < min(steps):
        yield (
            f"The run stops at {structure.stop_time_s:g} s, before its first step "
            "ends. ConfigureStopTime() takes nanoseconds: use macros.sec2nano()."
        )


def unscheduled(structure: Structure) -> Iterator[str]:
    """Find a module on no task that something waits for.

    A MuJoCo scene updates modules of its own, so nothing can be said beside one.
    """
    from Basilisk.utilities.SimulationBaseClass import (
        _isSubscribedTo,
        _iterMessageLeaves,
        _messageIdentity,
        _messageIsLinked,
    )

    if structure.of_kind("MJScene"):
        return
    for item in structure.unscheduled:
        name = f"{item.ModelTag or 'untagged'} ({type(item).__name__})"
        if type(item).__name__.endswith("Recorder"):
            yield f"{name} is on no task, so it records nothing."
            continue
        messages = dict(_iterMessageLeaves(item))
        if EFFECTORS & class_names(item) and any(
            "InMsg" in key and _messageIsLinked(message)
            for key, message in messages.items()
        ):
            yield f"{name} is on no task, so it never reads its input messages."
        for reader in structure.unresolved_inputs:
            if any(
                "OutMsg" in key
                and (
                    _isSubscribedTo(reader["message"], message)
                    or _messageIdentity(reader.get("recordedMessage"))
                    == _messageIdentity(message)
                )
                and not _is_written(message)
                for key, message in messages.items()
            ):
                yield (
                    f"{name} is on no task, so {reader['moduleTag']}.{reader['name']} "
                    "reads only zeros from it."
                )


def _is_written(message: Any) -> bool:
    if type(message).__name__.endswith("_C"):
        return bool(message.header.isWritten)
    return message.addSubscriber().isWritten()


def late_effector(structure: Structure) -> Iterator[str]:
    """Find an effector that takes each message in only after the next step.

    From one spacecraft update to the next, the producer must run, then the effector.
    """
    count = len(structure.modules)
    for effector in structure.effectors():
        late = [
            producer.name
            for producer in structure.producers(effector)
            if (crafts := _task_mates(structure, producer, effector))
            and all(
                (effector.place - craft.place) % count
                < (producer.place - craft.place) % count
                for craft in crafts
            )
        ]
        if late:
            sources = " and ".join(dict.fromkeys(late))
            yield (
                f"{effector.name} acts on {sources} one step "
                f"({effector.record['taskPeriod']:g} s) late. Run {sources}, then "
                f"{effector.name}, then the spacecraft."
            )


def _task_mates(structure: Structure, *modules: Module) -> list[Module]:
    """List the spacecraft on the one task that these modules share."""
    tasks = {module.record["taskName"] for module in modules}
    return [
        craft
        for craft in structure.of_kind("Spacecraft")
        if tasks == {craft.record["taskName"]}
    ]


# Dynamics


def loose_effector(structure: Structure) -> Iterator[str]:
    """Find an effector that nothing carries.

    An effector on another effector looks the same, so any attached one ends the check.
    """
    effectors = structure.effectors()
    may_carry = any(
        "StateEffector" in class_names(item) and item.getStateNameOfPosition()
        for item in [*(module.item for module in effectors), *structure.unscheduled]
    )
    if may_carry or not structure.of_kind("Spacecraft"):
        return
    for effector in effectors:
        if not effector.item.getStateNameOfPosition():
            yield (
                f"{effector.name} is on a task but on no spacecraft, so it does "
                "nothing. Add it with addStateEffector() or addDynamicEffector()."
            )


def joint_without_sync(structure: Structure) -> Iterator[str]:
    crafts = structure.of_kind("Spacecraft")
    if any(craft.item.isDynamicsSynced for craft in crafts):
        return
    for joint in structure.of_kind("ConstraintDynamicEffector"):
        yield (
            f"{joint.name} joins spacecraft that are integrated apart, so momentum is "
            "not conserved. Call first.syncDynamicsIntegration(second)."
        )


def thruster_without_cutoff(structure: Structure) -> Iterator[str]:
    for thrusters in structure.of_kind("ThrusterStateEffector"):
        if any(item.cutoffFrequency == 0 for item in list(thrusters.item.thrusterData)):
            yield (
                f"{thrusters.name} has a thruster whose cutoffFrequency (rad/s) is 0, "
                "so it gives no thrust."
            )


# Orbit


def bodies_at_the_origin(structure: Structure) -> Iterator[str]:
    for craft in structure.of_kind("Spacecraft"):
        names = [
            body.planetName
            for body in _bodies(craft)
            if not body.planetBodyInMsg.isLinked()
        ]
        if len(names) > 1:
            yield (
                f"{craft.name} is pulled by {' and '.join(names)} from one point: "
                "without a planetBodyInMsg, each sits at the origin."
            )


def falling_origin(structure: Structure) -> Iterator[str]:
    """Find a frame that falls with its planet while other bodies pull the craft."""
    for spice in structure.of_kind(*EPHEMERIDES):
        for craft in structure.of_kind("Spacecraft"):
            bodies = _bodies(craft)
            if (
                len(bodies) > 1
                and not any(body.isCentralBody for body in bodies)
                and any(_is_named(body, spice.item.zeroBase) for body in bodies)
                and spice.item.zeroBase.lower() not in SUN_CENTERED
            ):
                yield (
                    f"{craft.name} has no isCentralBody, so the other bodies pull it "
                    f"but not {spice.item.zeroBase}, the origin."
                )


def stale_planet(structure: Structure) -> Iterator[str]:
    """Find an environment model that reads a planet and a craft at two times."""
    for reader in structure.modules:
        producers = structure.producers(reader)
        for spice, craft in product(
            (item for item in producers if item.kind in EPHEMERIDES),
            (item for item in producers if item.kind == "Spacecraft"),
        ):
            if (
                spice.item.zeroBase.lower() not in SUN_CENTERED
                or _central_body(craft) is None
                or _follows_the_planet(reader)
            ):
                continue
            if (spice.place < reader.place) != (craft.place < reader.place) or (
                spice.record["taskPeriod"] > craft.record["taskPeriod"]
            ):
                yield (
                    f"{reader.name} reads the planet and {craft.name} at two different "
                    "times, and the planet moves far in between. Set "
                    f"zeroBase of {spice.name} to the planet."
                )


def _follows_the_planet(reader: Module) -> bool:
    """Tell whether a model moves both to one time, or only draws them."""
    return reader.kind == "VizInterface" or (
        hasattr(reader.item, "getExtrapolateScStateToStepMidpoint")
        and reader.item.getExtrapolateScStateToStepMidpoint()
    )


def ground_air_in_orbit(structure: Structure) -> Iterator[str]:
    for air in structure.of_kind("ExponentialAtmosphere"):
        if (
            air.item.scaleHeight > GROUND_AIR_SCALE_HEIGHT_M
            or air.item.baseDensity < GROUND_AIR_DENSITY
        ):
            continue
        for craft in structure.producers(air):
            orbit = _orbit(craft)
            if orbit is None:
                continue
            height = orbit.rPeriap - air.item.planetRadius
            if height > GROUND_AIR_CEILING_M:
                density = air.item.baseDensity * math.exp(
                    -height / air.item.scaleHeight
                )
                yield (
                    f"{air.name} fits air near the ground, and gives {density:.0e} "
                    f"kg/m^3 at the {height / 1e3:.0f} km where {craft.name} flies "
                    "lowest: far too thin. Set baseDensity and scaleHeight for that "
                    "height, or use msisAtmosphere."
                )


def air_of_a_round_earth(structure: Structure) -> Iterator[str]:
    for air in structure.of_kind("MsisAtmosphere"):
        if air.item.getPlanetPolarRadius() > 0 or (
            abs(air.item.planetRadius - EARTH_EQUATOR_M) > 1.0
        ):
            continue
        for craft in structure.producers(air):
            orbit = _orbit(craft)
            if orbit is None:
                continue
            error = (EARTH_EQUATOR_M - EARTH_POLE_M) * math.sin(orbit.i) ** 2
            if error > ROUND_EARTH_ERROR_M:
                yield (
                    f"{air.name} measures altitude from a sphere, so where "
                    f"{craft.name} flies farthest from the equator it takes the "
                    f"altitude {error / 1e3:.0f} km too low and the air too thick. "
                    f"Call setPlanetPolarRadius({EARTH_POLE_M}), and connect "
                    "planetPosInMsg."
                )


def wind_turned_by_hand(structure: Structure) -> Iterator[str]:
    """Find a wind whose planet turns otherwise than its own message says."""
    for module in structure.modules:
        wind = module.item
        if "WindBase" not in class_names(wind) or wind.getUseSpiceOmegaFlag():
            continue
        by_hand = np.ravel(wind.getPlanetOmega_N())
        if not (np.any(by_hand) and wind.planetPosInMsg.isWritten()):
            continue
        planet = wind.planetPosInMsg()
        spin = -np.transpose(planet.J20002Pfix) @ np.array(planet.J20002Pfix_dot)
        true = np.array([spin[2, 1], spin[0, 2], spin[1, 0]])
        if not np.any(true):
            continue
        error = np.linalg.norm(by_hand - true) / np.linalg.norm(true)
        if error > WIND_RATE_ERROR:
            yield (
                f"{module.name} turns the air as set by hand, {100 * error:.2g}% off "
                "the pole and rate in its planetPosInMsg. Leave out setPlanetOmega_N()."
            )


# Environment, sensors, power, and data


def no_shadow(structure: Structure) -> Iterator[str]:
    if not any(map(_central_body, structure.of_kind("Spacecraft"))):
        return
    for module in structure.modules:
        # An antenna reports its own unlinked eclipse message.
        if module.kind != "SimpleAntenna" and module.is_unlinked("sunEclipseInMsg"):
            yield (
                f"{module.name} gets full sunlight even behind the planet, because "
                "its sunEclipseInMsg is not connected."
            )


def still_station(structure: Structure) -> Iterator[str]:
    for station in structure.of_kind("GroundLocation"):
        if station.is_unlinked("planetInMsg"):
            yield (
                f"{station.name} does not turn with the planet, because its "
                "planetInMsg is not connected."
            )
        if station.item.minimumElevation > math.pi / 2:
            yield (
                f"{station.name} never gives access: its minimumElevation is "
                f"{station.item.minimumElevation:g} rad, more than 90 degrees."
            )


def field_of_2019(structure: Structure) -> Iterator[str]:
    for field in structure.of_kind("MagneticFieldWMM"):
        if field.item.epochDateFractionalYear < 0 and field.is_unlinked("epochInMsg"):
            yield (
                f"{field.name} gives the field of 2019. Set epochDateFractionalYear "
                "or connect epochInMsg."
            )


def _is_noisy(sensor: Any) -> bool:
    """Tell whether a sensor's noise is on; a size of 0 or less turns it off."""
    return any(
        np.any(np.asarray(getattr(sensor, name)) > 0)
        for name in NOISE_SIZES.get(type(sensor).__name__, ())
    )


def _noisy_sensors(structure: Structure) -> list[Any]:
    sensors = [module.item for module in structure.modules]
    for constellation in structure.of_kind("CSSConstellation"):
        sensors.extend(constellation.item.sensorList)
    return list(filter(_is_noisy, sensors))


def shared_noise(structure: Structure) -> Iterator[str]:
    groups = defaultdict(list)
    for sensor in _noisy_sensors(structure):
        kind = type(sensor).__name__
        groups[SAME_DRAWS.get(kind, kind), sensor.RNGSeed].append(sensor)
    for sensors in groups.values():
        if len(sensors) > 1:
            names = ", ".join(sensor.ModelTag or "untagged" for sensor in sensors)
            kinds = ", ".join(sorted({type(sensor).__name__ for sensor in sensors}))
            yield (
                f"{names} ({kinds}) draw the same random numbers. Give each its own "
                "RNGSeed."
            )


def growing_noise(structure: Structure) -> Iterator[str]:
    for sensor in structure.of_kind("SimpleNav", "PlanetNav"):
        jumps = np.any(np.asarray(sensor.item.PMatrix), axis=1)
        if np.any(jumps & (np.ravel(sensor.item.walkBounds) <= 0)):
            yield (
                f"{sensor.name} has noise that grows without limit: PMatrix is the "
                "size of each step's jump. Set walkBounds."
            )


def odd_power(structure: Structure) -> Iterator[str]:
    for sink in structure.of_kind("SimplePowerSink"):
        if sink.item.nodePowerOut > 0:
            yield (
                f"{sink.name} charges the battery: a load needs a negative "
                "nodePowerOut."
            )
    for battery in structure.of_kind("SimpleBattery"):
        if battery.item.storedCharge_Init == 0:
            yield f"{battery.name} starts empty: storedCharge_Init (J) is not set."


def lost_data(structure: Structure) -> Iterator[str]:
    for transmitter in structure.of_kind(*TRANSMITTERS):
        if transmitter.item.nodeBaudRate > 0:
            yield (
                f"{transmitter.name} fills the storage: a transmitter needs a negative "
                "nodeBaudRate."
            )
        elif transmitter.item.packetSize > 0:
            yield (
                f"{transmitter.name} goes on sending once the storage is empty: "
                "packetSize must be negative."
            )
    for storage in structure.of_kind("PartitionedStorageUnit"):
        for source in structure.producers(storage):
            if source.kind == "SimpleInstrument" and not source.item.nodeDataName:
                yield (
                    f"{storage.name} drops the data of {source.name}, which has no "
                    "nodeDataName."
                )


# Monte Carlo


def wasted_campaign(structure: Structure) -> Iterator[str]:
    campaign = structure.campaign
    if campaign is None:
        return
    if campaign.disperses_built:
        yield (
            "The Monte Carlo misses initial states: it disperses them after "
            "InitializeSimulation(). Call that in the execution function."
        )
    if not campaign.disperses_noise and _noisy_sensors(structure):
        yield (
            "The Monte Carlo gives the sensors the same noise in every run. Call "
            "setShouldDisperseSeeds(True)."
        )


CHECKS: tuple[Callable[[Structure], Iterator[str]], ...] = (
    stops_within_a_step,
    unscheduled,
    late_effector,
    loose_effector,
    joint_without_sync,
    thruster_without_cutoff,
    bodies_at_the_origin,
    falling_origin,
    stale_planet,
    ground_air_in_orbit,
    air_of_a_round_earth,
    wind_turned_by_hand,
    no_shadow,
    still_station,
    field_of_2019,
    shared_noise,
    growing_noise,
    odd_power,
    lost_data,
    wasted_campaign,
)
