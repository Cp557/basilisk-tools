"""Run the claims in the skill's subsystems.md, and on Monte Carlo, on Basilisk."""

import numpy as np
import pytest
from Basilisk.architecture import bskLogging, messaging
from Basilisk.fswAlgorithms import meanOEFeedback, thrMomentumManagement
from Basilisk.simulation import (
    ReactionWheelPower,
    coarseSunSensor,
    eclipse,
    imuSensor,
    mujoco,
    simpleBattery,
    simpleNav,
    simplePowerSink,
    simpleSolarPanel,
    starTracker,
)
from Basilisk.utilities import SimulationBaseClass, macros, orbitalMotion
from Basilisk.utilities.MonteCarlo.Controller import Controller
from Basilisk.utilities.MonteCarlo.Dispersions import NormalVectorCartDispersion
from flights import fly, make_craft, make_simulation

AU_M = 149_597_870_700.0


def planet_message(name, position):
    planet = messaging.SpicePlanetStateMsgPayload()
    planet.PlanetName, planet.PositionVector = name, position
    return messaging.SpicePlanetStateMsg().write(planet)


# Sensor noise


def navigation_errors(step_s, seeds, steps=2000, bound=0.0):
    """Return each navigator's position error for a spacecraft at rest at the origin."""
    craft = make_craft()
    noise, bounds = np.zeros((18, 18)), np.zeros(18)
    noise[:3, :3], bounds[:3] = np.eye(3), bound
    navigators = []
    for seed in seeds:
        navigator = simpleNav.SimpleNav()
        navigator.scStateInMsg.subscribeTo(craft.scStateOutMsg)
        navigator.PMatrix, navigator.walkBounds = noise.tolist(), bounds.tolist()
        if seed is not None:
            navigator.RNGSeed = seed
        navigators.append(navigator)
    recorders = [navigator.transOutMsg.recorder() for navigator in navigators]
    fly(make_simulation(step_s, craft, *navigators, *recorders), steps * step_s)
    return [np.array(recorder.r_BN_N) for recorder in recorders]


def test_sensors_share_their_noise_until_given_seeds() -> None:
    first, second, seeded = navigation_errors(1.0, (None, None, 7))
    assert np.array_equal(first, second)
    assert not np.allclose(first, seeded)


def test_navigation_noise_is_an_unbounded_walk_of_one_jump_per_step() -> None:
    errors = np.stack(navigation_errors(1.0, range(1, 41), steps=400))
    assert np.diff(errors, axis=1).std() == pytest.approx(1.0, rel=0.02)
    assert errors[:, 100].std() == pytest.approx(10.0, rel=0.2)
    assert errors[:, 400].std() == pytest.approx(20.0, rel=0.2)
    # The walk follows the steps, not the time.
    assert np.array_equal(errors[0], navigation_errors(0.25, (1,), steps=400)[0])
    bounded = navigation_errors(1.0, (1,), bound=5.0)[0]
    assert np.abs(bounded).max() == pytest.approx(5.0)


def test_other_sensors_make_independent_noise() -> None:
    size = 1e-3
    craft, sun = make_craft(), planet_message("sun", [AU_M, 0.0, 0.0])
    tracker, imu = starTracker.StarTracker(), imuSensor.ImuSensor()
    diode = coarseSunSensor.CoarseSunSensor()
    tracker.scStateInMsg.subscribeTo(craft.scStateOutMsg)
    imu.scStateInMsg.subscribeTo(craft.scStateOutMsg)
    diode.stateInMsg.subscribeTo(craft.scStateOutMsg)
    diode.sunInMsg.subscribeTo(sun)
    diode.nHat_B = [1.0, 0.0, 0.0]
    tracker.PMatrix = imu.PMatrixGyro = (size * np.eye(3)).tolist()
    diode.senNoiseStd = size
    recorders = [
        tracker.sensorOutMsg.recorder(),
        imu.sensorOutMsg.recorder(),
        diode.cssDataOutMsg.recorder(),
    ]
    fly(make_simulation(1.0, craft, tracker, imu, diode, *recorders), 4000.0)
    noises = (
        # A small turn is twice the vector part of its quaternion.
        2 * np.array(recorders[0].qInrtl2Case)[2:, 1],
        np.array(recorders[1].AngVelPlatform)[2:, 0],
        np.array(recorders[2].OutputData)[2:],
    )
    for noise in noises:
        assert noise[-1000:].std() == pytest.approx(size, rel=0.1)
        assert abs(np.corrcoef(noise[:-1], noise[1:])[0, 1]) < 0.1


# Power


def battery_after(power_w, seconds, **settings):
    sink, battery = simplePowerSink.SimplePowerSink(), simpleBattery.SimpleBattery()
    sink.nodePowerOut, battery.storageCapacity = power_w, 1000.0
    for name, value in settings.items():
        setattr(battery, name, value)
    battery.addPowerNodeToModel(sink.nodePowerOutMsg)
    fly(make_simulation(1.0, sink, battery), seconds)
    status = battery.batPowerOutMsg.read()
    return status.storageLevel, status.currentNetPower


def test_a_battery_counts_joules_from_empty_and_loads_outlive_it() -> None:
    assert battery_after(10.0, 20.0) == (200.0, 10.0)
    assert battery_after(-10.0, 20.0, storedCharge_Init=500.0) == (300.0, -10.0)
    assert battery_after(-10.0, 20.0, storedCharge_Init=50.0) == (0.0, -10.0)


def test_a_panel_sees_no_shadow_without_an_eclipse_message() -> None:
    craft = make_craft(r_CN_NInit=[-7.0e6, 0.0, 0.0])
    sun = planet_message("sun", [AU_M, 0.0, 0.0])
    earth = planet_message("earth", [0.0, 0.0, 0.0])
    shadow = eclipse.Eclipse()
    shadow.sunInMsg.subscribeTo(sun)
    shadow.addPlanetToModel(earth)
    shadow.addSpacecraftToModel(craft.scStateOutMsg)
    panels = [simpleSolarPanel.SimpleSolarPanel() for _ in range(2)]
    for panel in panels:
        panel.setPanelParameters([1.0, 0.0, 0.0], 1.0, 0.3)
        panel.sunInMsg.subscribeTo(sun)
        panel.stateInMsg.subscribeTo(craft.scStateOutMsg)
    panels[1].sunEclipseInMsg.subscribeTo(shadow.eclipseOutMsgs[0])
    fly(make_simulation(1.0, craft, shadow, *panels), 2.0)
    unconnected, connected = [panel.nodePowerOutMsg.read().netPower for panel in panels]
    assert unconnected == pytest.approx(0.3 * 1361.0, rel=1e-3)
    assert connected == 0.0


@pytest.mark.parametrize(("efficiency", "expected"), [(None, -10.0), (0.5, 5.0)])
def test_braking_a_wheel_costs_power_by_default(efficiency, expected) -> None:
    wheel = messaging.RWConfigLogMsgPayload()
    wheel.Omega, wheel.u_current = 100.0, -0.1
    message = messaging.RWConfigLogMsg().write(wheel)
    power = ReactionWheelPower.ReactionWheelPower()
    power.rwStateInMsg.subscribeTo(message)
    if efficiency is not None:
        power.mechToElecEfficiency = efficiency
    fly(make_simulation(1.0, power), 1.0)
    assert power.nodePowerOutMsg.read().netPower == pytest.approx(expected)


# Momentum dumping and formation control


def test_momentum_management_decides_once_per_reset() -> None:
    wheels, speeds = messaging.RWArrayConfigMsgPayload(), messaging.RWSpeedMsgPayload()
    wheels.GsMatrix_B, wheels.JsList, wheels.numRW = [1.0, 0.0, 0.0], [0.1], 1
    speeds.wheelSpeeds = [5.0]
    wheel_message = messaging.RWArrayConfigMsg().write(wheels)
    speed_message = messaging.RWSpeedMsg().write(speeds)
    manager = thrMomentumManagement.thrMomentumManagement()
    manager.hs_min = 1.0
    manager.rwConfigDataInMsg.subscribeTo(wheel_message)
    manager.rwSpeedsInMsg.subscribeTo(speed_message)
    simulation = make_simulation(1.0, manager)

    def requested():
        return list(manager.deltaHOutMsg.read().torqueRequestBody)

    fly(simulation, 5.0)
    speeds.wheelSpeeds = [50.0]
    speed_message.write(speeds, simulation.TotalSim.CurrentNanos)
    fly(simulation, 20.0)
    assert requested() == [0.0, 0.0, 0.0]
    manager.Reset(simulation.TotalSim.CurrentNanos)
    fly(simulation, 30.0)
    assert requested() == pytest.approx([-4.0, 0.0, 0.0])


def test_mean_element_feedback_takes_a_relative_semi_major_axis() -> None:
    axis_m, gap_m = 7.0e6, 100.0
    mu = orbitalMotion.MU_EARTH * 1e9

    def state_at(semi_major_axis):
        elements = orbitalMotion.ClassicElements()
        elements.a, elements.e, elements.i = semi_major_axis, 0.01, 0.9
        elements.Omega, elements.omega, elements.f = 0.2, 0.3, 0.3
        state = messaging.NavTransMsgPayload()
        state.r_BN_N, state.v_BN_N = orbitalMotion.elem2rv(mu, elements)
        return messaging.NavTransMsg().write(state)

    chief, deputy = state_at(axis_m), state_at(axis_m + gap_m)

    def force_with_target(target):
        control = meanOEFeedback.meanOEFeedback()
        control.chiefTransInMsg.subscribeTo(chief)
        control.deputyTransInMsg.subscribeTo(deputy)
        control.targetDiffOeMean = [target, 0.0, 0.0, 0.0, 0.0, 0.0]
        control.K = (1e7 * np.eye(6)).ravel().tolist()
        control.mu, control.req, control.J2 = mu, orbitalMotion.REQ_EARTH * 1e3, 0.0
        fly(make_simulation(1.0, control), 1.0)
        return np.linalg.norm(control.forceOutMsg.read().forceRequestInertial)

    assert force_with_target(gap_m / axis_m) < 1e-6
    assert force_with_target(gap_m) > 1e5


# MuJoCo


def scene_of(*bodies, options=""):
    scene = mujoco.MJScene(
        f"<mujoco>{options}<worldbody>{''.join(bodies)}</worldbody></mujoco>"
    )
    return scene, make_simulation(0.1, scene)


def box(name, x_m=0.0, inside="", motion="<freejoint/>", settings="", turn="0 0 0"):
    """Describe a box whose sides are 1 m."""
    return (
        f'<body name="{name}" pos="{x_m} 0 0" euler="{turn}">{motion}'
        f'<geom type="box" size=".5 .5 .5" {settings}/>{inside}</body>'
    )


def state_in(scene, name):
    return scene.getBody(name).getOrigin().stateOutMsg.read()


def test_shapes_of_separate_bodies_push_each_other_away() -> None:
    def speed_with(settings):
        first, second = box("a", settings=settings), box("b", 0.95, settings=settings)
        scene, simulation = scene_of(first, second)
        fly(simulation, 5.0)
        return state_in(scene, "b").v_BN_N[0]

    assert speed_with("") > 1.0
    assert speed_with('contype="0" conaffinity="0"') == 0.0
    # A body and its direct parent do not collide.
    hinge = '<joint type="slide" axis="1 0 0"/>'
    scene, simulation = scene_of(box("a", inside=box("b", 0.95, motion=hinge)))
    fly(simulation, 5.0)
    assert state_in(scene, "b").v_BN_N[0] == 0.0


def test_a_box_is_sized_by_halves_and_as_dense_as_water() -> None:
    scene, simulation = scene_of(box("a"))
    fly(simulation, 0.1)
    mass = scene.getBody("a").massPropertiesOutMsg.read().massSC
    assert mass == pytest.approx(1000.0)


def test_a_scene_reads_degrees_and_ignores_its_own_gravity() -> None:
    scene, simulation = scene_of(
        box("a", turn="0 0 90"), options='<option gravity="0 0 -9.81"/>'
    )
    fly(simulation, 5.0)
    state = state_in(scene, "a")
    assert state.sigma_BN == pytest.approx([0.0, 0.0, np.tan(np.pi / 8)])
    assert list(state.r_BN_N) == [0.0, 0.0, 0.0]


def test_a_scene_takes_its_state_only_after_initialization() -> None:
    xml = f"<mujoco><worldbody>{box('a')}</worldbody></mujoco>"
    with pytest.raises(bskLogging.BasiliskError):
        mujoco.MJScene(xml).getBody("a").setVelocity([1.0, 0.0, 0.0])
    scene, simulation = scene_of(box("a"))
    scene.getBody("a").setVelocity([1.0, 0.0, 0.0])
    fly(simulation, 5.0)
    assert state_in(scene, "a").r_BN_N[0] == pytest.approx(5.0)


# Monte Carlo


def campaign(
    initialize_early=False,
    disperse_seeds=False,
    broken=False,
    processes=1,
    archive=None,
):
    """Disperse a velocity in three runs; return speeds, seeds, and failed runs."""
    speeds, seeds = [], []

    def build():
        simulation = SimulationBaseClass.SimBaseClass()
        process = simulation.CreateNewProcess("process")
        process.addTask(simulation.CreateNewTask("task", macros.sec2nano(1.0)))
        craft = simulation.craft = make_craft()
        navigator = simpleNav.SimpleNav()
        navigator.scStateInMsg.subscribeTo(craft.scStateOutMsg)
        # The spacecraft runs last but was added first, so it is TaskModels[0].
        simulation.AddModelToTask("task", craft, 1)
        simulation.AddModelToTask("task", navigator, 2)
        if initialize_early:
            simulation.InitializeSimulation()
        return simulation

    def execute(simulation):
        if broken:
            raise ValueError("this run is broken")
        if not initialize_early:
            simulation.InitializeSimulation()
        fly(simulation, 10.0)
        speeds.append(np.linalg.norm(simulation.craft.scStateOutMsg.read().v_BN_N))
        seeds.append(simulation.craft.RNGSeed)

    controller = Controller()
    controller.setSimulationFunction(build)
    controller.setExecutionFunction(execute)
    controller.setExecutionCount(3)
    controller.setThreadCount(processes)
    controller.setShouldDisperseSeeds(disperse_seeds)
    controller.addDispersion(
        NormalVectorCartDispersion("TaskList[0].TaskModels[0].hub.v_CN_NInit", 10.0, 1)
    )
    if archive is not None:
        controller.setArchiveDir(str(archive))
    failed = controller.executeSimulations()
    return speeds, seeds, failed


def test_dispersions_miss_a_simulation_that_is_already_initialized() -> None:
    assert len(set(campaign()[0])) == 3
    assert campaign(initialize_early=True)[0] == [0.0, 0.0, 0.0]


def test_runs_share_their_noise_unless_seeds_are_dispersed() -> None:
    assert len(set(campaign()[1])) == 1
    assert len(set(campaign(disperse_seeds=True)[1])) == 3
    assert Controller().simParams.shouldDisperseSeeds is False


def test_failed_runs_are_returned_and_not_raised() -> None:
    assert campaign(broken=True) == ([], [], [0, 1, 2])
    # Functions defined inside another cannot reach a worker process.
    assert campaign(processes=2) == ([], [], [0, 1, 2])


def test_a_campaign_deletes_what_its_archive_held(tmp_path) -> None:
    archive = tmp_path / "archive"
    archive.mkdir()
    (archive / "notes.txt").write_text("from the last campaign")
    campaign(archive=archive)
    assert (archive / "run0.json").is_file()
    assert not (archive / "notes.txt").exists()
