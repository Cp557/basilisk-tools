"""Run the claims in the skill's attitude-dynamics.md and telemetry.md on Basilisk."""

import pkgutil
from importlib import import_module
from itertools import pairwise
from types import SimpleNamespace

import Basilisk.simulation as simulation_package
import numpy as np
import pytest
from Basilisk.architecture import bskLogging, messaging
from Basilisk.fswAlgorithms import mrpFeedback, rwMotorTorque
from Basilisk.simulation import (
    GravityGradientEffector,
    MtbEffector,
    constraintDynamicEffector,
    eclipse,
    extForceTorque,
    facetSRPDynamicEffector,
    fuelTank,
    magneticFieldCenteredDipole,
    magneticFieldWMM,
    radiationPressure,
    reactionWheelStateEffector,
    spinningBodyNDOFStateEffector,
    thrusterDynamicEffector,
    thrusterStateEffector,
)
from Basilisk.utilities import (
    RigidBodyKinematics,
    orbitalMotion,
    simIncludeGravBody,
)
from Basilisk.utilities.supportDataTools.dataFetcher import DataFile, get_path
from flights import INERTIA, MASS_KG, fly, make_craft, make_simulation

ROTOR = 0.05
WHEEL_TORQUE_NM = 0.02
SKEW_AXES = np.array([[1.0, 0.0, 0.0], [0.6, 0.8, 0.0], [0.0, 0.6, 0.8]])
AU_M = 149_597_870_700.0
LIGHT_M_S = 299_792_458.0


def state_of(craft):
    """Copy the spacecraft's state out of its live message."""
    state = craft.scStateOutMsg.read()
    names = ("r_BN_N", "v_BN_N", "sigma_BN", "omega_BN_B")
    return SimpleNamespace(**{name: np.array(getattr(state, name)) for name in names})


def angle_deg(one, other):
    """Return the rotation angle between two attitudes, accurate when small."""
    turn = (
        RigidBodyKinematics.MRP2C(one.sigma_BN)
        @ RigidBodyKinematics.MRP2C(other.sigma_BN).T
    )
    sine = np.linalg.norm((turn - turn.T)[[0, 0, 1], [1, 2, 2]]) / 2
    return np.degrees(np.arctan2(sine, (np.trace(turn) - 1) / 2))


# Scheduling and messages


def test_read_returns_a_live_view() -> None:
    craft = make_craft(v_CN_NInit=[3.0, 0.0, 0.0])
    simulation = make_simulation(1.0, craft)
    fly(simulation, 1.0)
    payload = craft.scStateOutMsg.read()
    assert payload.r_BN_N[0] == pytest.approx(3.0)
    fly(simulation, 2.0)
    assert payload.r_BN_N[0] == pytest.approx(6.0)


def fly_wheel(
    *,
    order="effector first",
    duration_s=10.0,
    model="BalancedWheels",
    counted=False,
):
    craft = make_craft()
    wheels = reactionWheelStateEffector.ReactionWheelStateEffector()
    wheels.includeWheelMassProperties = counted
    wheel = reactionWheelStateEffector.RWConfigPayload()
    wheel.gsHat_B, wheel.w2Hat0_B, wheel.w3Hat0_B = [0, 0, 1], [1, 0, 0], [0, 1, 0]
    wheel.rWB_B = [0.0, 0.0, 0.0]
    wheel.Js, wheel.Jt, wheel.Jg, wheel.mass = ROTOR, ROTOR / 2, ROTOR / 2, 2.0
    wheel.Omega = 100.0
    wheel.RWModel = getattr(messaging, model)
    wheels.addReactionWheel(wheel)
    craft.addStateEffector(wheels)
    command = messaging.ArrayMotorTorqueMsg()
    wheels.rwMotorCmdInMsg.subscribeTo(command)
    modules = {
        "effector first": (wheels, craft),
        "spacecraft first": (craft, wheels),
        "effector unscheduled": (craft,),
    }[order]
    simulation = make_simulation(0.1, *modules)
    fly(simulation, 0.0)
    command.write(messaging.ArrayMotorTorqueMsgPayload(motorTorque=[WHEEL_TORQUE_NM]))
    fly(simulation, duration_s)
    return SimpleNamespace(
        rate=state_of(craft).omega_BN_B[2],
        speed=wheels.rwSpeedOutMsg.read().wheelSpeeds[0],
        mass=craft.dynManager.getPropertyReference("m_SC")[0][0],
    )


def test_effectors_must_be_scheduled_before_the_spacecraft() -> None:
    on_time = fly_wheel(duration_s=1.0).rate
    assert fly_wheel(order="spacecraft first", duration_s=1.0).rate == pytest.approx(
        0.9 * on_time
    )
    assert fly_wheel(order="effector unscheduled").rate == 0.0


@pytest.mark.parametrize(("run_first", "steps_acted"), [(True, 0), (False, 1)])
def test_a_command_written_before_running_to_now_acts_a_step_early(
    run_first, steps_acted
) -> None:
    craft = make_craft()
    twist = extForceTorque.ExtForceTorque()
    command = messaging.CmdTorqueBodyMsg()
    twist.cmdTorqueInMsg.subscribeTo(command)
    craft.addDynamicEffector(twist)
    simulation = make_simulation(0.1, twist, craft)
    fly(simulation, 0.9)
    payload = messaging.CmdTorqueBodyMsgPayload(torqueRequestBody=[0.0, 0.0, 6.0])
    if run_first:
        fly(simulation, 1.0)
        command.write(payload)
    else:
        command.write(payload)
        fly(simulation, 1.0)
    # The command is for 1.0 s, so nothing should have turned yet.
    assert state_of(craft).omega_BN_B[2] == pytest.approx(0.1 * steps_acted)


# Reaction wheels


def test_hub_carries_a_balanced_rotor_and_speed_is_relative_to_it() -> None:
    result = fly_wheel()
    impulse = WHEEL_TORQUE_NM * 10.0
    assert result.rate == pytest.approx(-impulse / (INERTIA[2, 2] - ROTOR))
    assert ROTOR * (result.speed + result.rate) == pytest.approx(100 * ROTOR + impulse)


def test_only_fully_coupled_wheels_add_their_mass_unless_asked() -> None:
    masses = {
        model: fly_wheel(model=model, duration_s=0.1).mass
        for model in ("BalancedWheels", "JitterSimple", "JitterFullyCoupled")
    }
    assert masses == {
        "BalancedWheels": MASS_KG,
        "JitterSimple": MASS_KG,
        "JitterFullyCoupled": MASS_KG + 2.0,
    }
    assert fly_wheel(counted=True, duration_s=0.1).mass == MASS_KG + 2.0


def test_wheel_axes_are_listed_one_after_another() -> None:
    wanted = np.array([0.1, 0.2, 0.3])
    config = messaging.RWArrayConfigMsgPayload(
        numRW=3, GsMatrix_B=SKEW_AXES.ravel().tolist(), JsList=[ROTOR] * 3, uMax=[1] * 3
    )
    config_message = messaging.RWArrayConfigMsg().write(config)
    request = messaging.CmdTorqueBodyMsg().write(
        messaging.CmdTorqueBodyMsgPayload(torqueRequestBody=wanted.tolist())
    )
    mapping = rwMotorTorque.rwMotorTorque()
    mapping.controlAxes_B = np.eye(3).ravel().tolist()
    mapping.rwParamsInMsg.subscribeTo(config_message)
    mapping.vehControlInMsg.subscribeTo(request)
    fly(make_simulation(0.1, mapping), 0.1)
    motors = np.array(mapping.rwMotorTorqueOutMsg.read().motorTorque[:3])
    assert -motors @ SKEW_AXES == pytest.approx(wanted)


# Magnetic torque bars


def make_bars(craft, matrix, dipoles, field_message):
    bars = MtbEffector.MtbEffector()
    count = len(dipoles)
    bars.mtbParamsInMsg.subscribeTo(
        messaging.MTBArrayConfigMsg().write(
            messaging.MTBArrayConfigMsgPayload(
                numMTB=count, maxMtbDipoles=[10.0] * count, GtMatrix_B=matrix
            )
        )
    )
    bars.mtbCmdInMsg.subscribeTo(
        messaging.MTBCmdMsg().write(messaging.MTBCmdMsgPayload(mtbDipoleCmds=dipoles))
    )
    bars.magInMsg.subscribeTo(field_message)
    craft.addDynamicEffector(bars)
    return bars


def test_torque_bar_axes_are_row_major() -> None:
    field, dipoles = [2e-5, -1e-5, 3e-5], [1.0, 2.0, 3.0]
    message = messaging.MagneticFieldMsg().write(
        messaging.MagneticFieldMsgPayload(magField_N=field)
    )
    craft = make_craft()
    bars = make_bars(craft, SKEW_AXES.T.ravel().tolist(), dipoles, message)
    fly(make_simulation(0.1, bars, craft), 0.1)
    torque = INERTIA @ state_of(craft).omega_BN_B / 0.1
    assert torque == pytest.approx(np.cross(dipoles @ SKEW_AXES, field), rel=1e-5)


def world_field(year=2026.5, path=None):
    field = magneticFieldWMM.MagneticFieldWMM()
    field.configureWMMFile(str(path or get_path(DataFile.MagneticFieldData.WMM)))
    if year is not None:
        field.epochDateFractionalYear = year
    return field


def fly_magnetic(step_s, duration_s, *, dipole=5.0, field=None, sigma=0.0):
    """Tumble a small satellite in low orbit; return its state and the field."""
    bodies = simIncludeGravBody.gravBodyFactory()
    earth = bodies.createEarth()
    earth.isCentralBody = True
    orbit = orbitalMotion.ClassicElements()
    orbit.a, orbit.e, orbit.i = 6_900_000.0, 0.001, 1.7
    orbit.Omega, orbit.omega, orbit.f = 0.8, 0.3, 0.2
    position, velocity = orbitalMotion.elem2rv(earth.mu, orbit)
    craft = make_craft(
        10.0,
        INERTIA / 10,
        r_CN_NInit=position,
        v_CN_NInit=velocity,
        omega_BN_BInit=[0.01, -0.02, 0.015],
        sigma_BNInit=[sigma, 0.0, 0.0],
    )
    bodies.addBodiesTo(craft)
    field = field or world_field()
    field.addSpacecraftToModel(craft.scStateOutMsg)
    bars = make_bars(craft, [0.6, 0.8, 0.0], [dipole], field.envOutMsgs[0])
    fly(make_simulation(step_s, field, bars, craft), duration_s)
    return state_of(craft), np.array(field.envOutMsgs[0].read().magField_N)


def test_a_midpoint_field_converges_a_power_faster_than_a_held_one() -> None:
    def attitude(step_s, midpoint):
        field = world_field()
        field.setExtrapolateScStateToStepMidpoint(midpoint)
        return fly_magnetic(step_s, 300.0, field=field)[0]

    reference = attitude(0.02, midpoint=True)

    def errors(midpoint):
        return [angle_deg(attitude(step, midpoint), reference) for step in (1.0, 0.5)]

    held, at_midpoint = errors(False), errors(True)
    assert held[0] / held[1] == pytest.approx(2.0, rel=0.1)
    assert at_midpoint[0] / at_midpoint[1] == pytest.approx(4.0, rel=0.1)
    assert at_midpoint[0] < held[0] / 20


def test_world_magnetic_model_defaults_to_2019() -> None:
    _, default = fly_magnetic(1.0, 1.0, field=world_field(year=None))
    _, start_of_2019 = fly_magnetic(1.0, 1.0, field=world_field(year=2019.0))
    _, now = fly_magnetic(1.0, 1.0)
    assert default == pytest.approx(start_of_2019, rel=1e-6)
    assert np.linalg.norm(default - now) > 1e-7


def test_world_magnetic_model_takes_its_degree_from_the_file(tmp_path) -> None:
    lines = get_path(DataFile.MagneticFieldData.WMM).read_text().splitlines()
    terms = [line for line in lines[1:] if line.strip() and line[:4] != "9999"]
    assert max(int(line.split()[0]) for line in terms) == 12
    extra = [f" 13 {m:2d} {0 if m else 5000:9.1f}" + "      0.0" * 3 for m in range(14)]
    path = tmp_path / "degree13.COF"
    path.write_text("\n".join([lines[0], *terms, *extra, *["9" * 48] * 2]) + "\n")
    _, higher = fly_magnetic(1.0, 1.0, field=world_field(path=path))
    _, shipped = fly_magnetic(1.0, 1.0)
    assert np.linalg.norm(higher - shipped) > 1e-6


def test_centered_dipole_differs_from_the_world_magnetic_model() -> None:
    dipole = magneticFieldCenteredDipole.MagneticFieldCenteredDipole()
    # WMM2025's degree-1 terms (T) and reference radius (m).
    dipole.g10, dipole.g11, dipole.h11 = -29351.8e-9, -1410.8e-9, 4545.4e-9
    dipole.planetRadius = 6_371_200.0
    _, simple = fly_magnetic(1.0, 600.0, field=dipole)
    _, full = fly_magnetic(1.0, 600.0)
    assert np.linalg.norm(simple - full) > 0.1 * np.linalg.norm(full)


def test_fixed_dipoles_grow_a_small_attitude_difference() -> None:
    def gap(dipole):
        pair = [
            fly_magnetic(1.0, 2400.0, dipole=dipole, sigma=sigma)[0]
            for sigma in (0.0, 1e-7)
        ]
        return angle_deg(*pair)

    assert gap(5.0) > 20 * gap(0.0)


# Thrusters


def make_thruster(carrier, position=(0, 0, 0), direction=(1, 0, 0), *, segment=()):
    """Add a 1 N thruster to a craft or a chain's segment; return it and its command."""
    config = thrusterDynamicEffector.THRSimConfig()
    config.thrLoc_B = [[float(x)] for x in position]
    config.thrDir_B = [[float(x)] for x in direction]
    config.MaxThrust, config.steadyIsp = 1.0, 200.0
    thrusters = thrusterDynamicEffector.ThrusterDynamicEffector()
    thrusters.addThruster(config)
    carrier.addDynamicEffector(thrusters, *segment)
    command = messaging.THRArrayOnTimeCmdMsg()
    thrusters.cmdsInMsg.subscribeTo(command)
    return thrusters, command


def fire(simulation, command, *on_times, stamped=True):
    """Command one on-time per 0.1 s step."""
    for index, on_time in enumerate(on_times):
        fly(simulation, 0.1 * index)
        now = simulation.TotalSim.CurrentNanos if stamped else 0
        command.write(
            messaging.THRArrayOnTimeCmdMsgPayload(OnTimeRequest=[on_time]), now
        )


def impulse(*on_times, **how):
    craft = make_craft()
    thrusters, command = make_thruster(craft)
    simulation = make_simulation(0.1, thrusters, craft)
    fire(simulation, command, *on_times, **how)
    fly(simulation, 2.0)
    return state_of(craft).v_BN_N[0] * MASS_KG


def test_only_a_pulse_ending_inside_a_step_is_rounded() -> None:
    assert impulse(1.0) == pytest.approx(1.0)
    assert impulse(0.13) == pytest.approx(0.1 + 0.1 / 6)


def test_thruster_commands_with_a_repeated_time_are_ignored() -> None:
    assert impulse(0.1, 0.1, 0.1) == pytest.approx(0.3)
    assert impulse(0.1, 0.1, 0.1, stamped=False) == pytest.approx(0.1)


@pytest.mark.parametrize(("cutoff_rad_s", "expected"), [(None, 0.0), (100.0, 0.13)])
def test_state_effector_thrusters_need_a_cutoff_frequency(
    cutoff_rad_s, expected
) -> None:
    craft = make_craft()
    config = thrusterStateEffector.THRSimConfig()
    config.thrLoc_B, config.thrDir_B = [[0.0]] * 3, [[1.0], [0.0], [0.0]]
    config.MaxThrust, config.steadyIsp = 1.0, 200.0
    if cutoff_rad_s:
        config.cutoffFrequency = cutoff_rad_s
    thrusters = thrusterStateEffector.ThrusterStateEffector()
    thrusters.addThruster(config)
    craft.addStateEffector(thrusters)
    command = messaging.THRArrayOnTimeCmdMsg()
    thrusters.cmdsInMsg.subscribeTo(command)
    simulation = make_simulation(0.1, thrusters, craft)
    fire(simulation, command, 0.13)
    fly(simulation, 2.0)
    assert state_of(craft).v_BN_N[0] * MASS_KG == pytest.approx(expected)


def test_an_empty_tank_does_not_stop_its_thruster() -> None:
    craft = make_craft()
    thrusters, command = make_thruster(craft)
    tank = fuelTank.FuelTank()
    model = fuelTank.FuelTankModelConstantVolume()
    model.propMassInit, model.radiusTankInit = 1e-3, 0.1
    model.r_TcT_TInit = [[0.0]] * 3
    tank.setTankModel(model)
    tank.addThrusterSet(thrusters)
    craft.addStateEffector(tank)
    simulation = make_simulation(0.1, thrusters, tank, craft)
    fire(simulation, command, 10.0)
    fly(simulation, 10.0)
    assert tank.fuelTankOutMsg.read().fuelMass == 0.0
    # A gram of propellant gives 2 N s, but the thruster still gives 1 N for 10 s.
    assert state_of(craft).v_BN_N[0] * MASS_KG == pytest.approx(10.0, rel=1e-3)


# Joined spacecraft

SECOND_INERTIA = np.diag([1.0, 2.0, 3.0])


def angular_momentum(state, mass, inertia):
    """Return a hub's angular momentum about the inertial origin."""
    spin = RigidBodyKinematics.MRP2C(state.sigma_BN).T @ inertia @ state.omega_BN_B
    return mass * np.cross(state.r_BN_N, state.v_BN_N) + spin


def fly_joined(
    step_s,
    duration_s,
    *,
    sync=True,
    twist_nm=0.0,
    spin=(0.0, 0.0, 0.0),
    status=1,
    slide_damping=200.0,
):
    """Fly two spacecraft joined at one point; return both states."""
    first = make_craft()
    second = make_craft(
        30.0,
        SECOND_INERTIA,
        r_CN_NInit=[1.0, 0.0, 0.0],
        omega_BN_BInit=spin,
    )
    joint = constraintDynamicEffector.ConstraintDynamicEffector()
    joint.setR_P1B1_B1([0.5, 0.0, 0.0])
    joint.setR_P2B2_B2([-0.5, 0.0, 0.0])
    joint.setR_P2P1_B1Init([0.0, 0.0, 0.0])
    joint.setK_d(1000.0)
    joint.setC_d(slide_damping)
    joint.setK_a(8.0)
    joint.setC_a(8.0)
    joint.effectorStatusInMsg.subscribeTo(
        messaging.DeviceStatusMsg().write(
            messaging.DeviceStatusMsgPayload(deviceStatus=status)
        )
    )
    twists = []
    for craft, torque in ((first, twist_nm), (second, -twist_nm)):
        craft.addDynamicEffector(joint)
        twist = extForceTorque.ExtForceTorque()
        twist.extTorquePntB_B = [0.0, 0.0, torque]
        craft.addDynamicEffector(twist)
        twists.append(twist)
    if sync:
        first.syncDynamicsIntegration(second)
    fly(make_simulation(step_s, *twists, first, second, joint), duration_s)
    return state_of(first), state_of(second)


def test_joined_spacecraft_need_synced_integration() -> None:
    def momentum(sync):
        first, second = fly_joined(0.01, 2.0, sync=sync, spin=(0.0, 0.02, 0.05))
        return np.linalg.norm(MASS_KG * first.v_BN_N + 30.0 * second.v_BN_N)

    # The second hub starts at rest, so the pair has no linear momentum.
    assert momentum(sync=True) < 1e-12
    assert momentum(sync=False) > 1e-3


def test_joint_twists_four_times_its_gain_until_switched_off() -> None:
    held = fly_joined(0.02, 60.0, twist_nm=0.01)
    assert np.radians(angle_deg(*held)) == pytest.approx(4 * 0.01 / 8.0, rel=1e-3)
    assert angle_deg(*fly_joined(0.02, 60.0, twist_nm=0.01, status=0)) > 90.0


def test_one_joint_docks_and_releases() -> None:
    first = make_craft()
    # The gap of 0.1 m closes in 5 s.
    second = make_craft(30.0, r_CN_NInit=[1.1, 0.0, 0.0], v_CN_NInit=[-0.02, 0.0, 0.0])
    joint = constraintDynamicEffector.ConstraintDynamicEffector()
    joint.setR_P1B1_B1([0.5, 0.0, 0.0])
    joint.setR_P2B2_B2([-0.5, 0.0, 0.0])
    joint.setR_P2P1_B1Init([0.0, 0.0, 0.0])
    joint.setK_d(1000.0)
    joint.setC_d(200.0)
    joint.setK_a(400.0)
    joint.setC_a(200.0)
    status = messaging.DeviceStatusMsg()
    joint.effectorStatusInMsg.subscribeTo(status)
    for craft in (first, second):
        craft.addDynamicEffector(joint)
    first.syncDynamicsIntegration(second)

    def command(value):
        now = simulation.TotalSim.CurrentNanos if simulation else 0
        status.write(messaging.DeviceStatusMsgPayload(deviceStatus=value), now)

    def motion():
        one, other = state_of(first), state_of(second)
        return other.r_BN_N[0] - one.r_BN_N[0], np.array([one.v_BN_N, other.v_BN_N])

    simulation = None
    command(0)
    simulation = make_simulation(0.01, joint, first, second)
    fly(simulation, 3.0)
    assert motion()[1][1, 0] == -0.02
    apart_m = motion()[0]
    command(1)
    fly(simulation, 3.01)
    # The pull starts at K_d times the gap, plus C_d times the closing speed.
    pull_n = 1000.0 * (apart_m - 1.0) - 200.0 * 0.02
    assert -(motion()[1][1, 0] + 0.02) * 30.0 / 0.01 == pytest.approx(pull_n, rel=0.1)
    fly(simulation, 60.0)
    together_m, held = motion()
    assert together_m == pytest.approx(1.0, abs=1e-6)
    assert held[:, 0] == pytest.approx(-0.02 * 30.0 / 80.0)
    command(0)
    fly(simulation, 120.0)
    assert np.array_equal(motion()[1], held)


def test_joint_damping_c_d_adds_angular_momentum_at_any_step() -> None:
    spin = np.array([0.0, 0.02, 0.05])

    def gain(step_s, **damping):
        first, second = fly_joined(step_s, 5.0, spin=spin, **damping)
        total = angular_momentum(first, MASS_KG, INERTIA) + angular_momentum(
            second, 30.0, SECOND_INERTIA
        )
        return np.linalg.norm(total - SECOND_INERTIA @ spin)

    coarse, fine = gain(0.01), gain(0.005)
    assert coarse > 1e-6
    assert fine == pytest.approx(coarse, rel=0.01)
    assert gain(0.005, slide_damping=1e-9) < 1e-4 * fine


def test_a_step_too_long_for_the_joint_fails() -> None:
    _, second = fly_joined(0.1, 5.0, spin=(0.0, 0.02, 0.05))
    assert not np.isfinite(second.r_BN_N).all()


# Hinged bodies

OUTER_KG = 25.0
OUTER_INERTIA = np.diag([1.0, 10.0, 10.0])


def make_body(axis=(0.0, 0.0, 1.0), *, massless=False, hinge_m=0.0, arm_m=0.0, rate=0):
    """Make a body on a free hinge, its center of mass `arm_m` along x from it."""
    body = spinningBodyNDOFStateEffector.SpinningBody()
    body.setMass(0.0 if massless else OUTER_KG)
    body.setISPntSc_S((OUTER_INERTIA * (not massless)).tolist())
    body.setDCM_S0P(np.eye(3).tolist())
    body.setR_SP_P([hinge_m, 0.0, 0.0])
    body.setR_ScS_S([arm_m, 0.0, 0.0])
    body.setSHat_S(list(axis))
    body.setThetaDotInit(rate)
    return body


def add_chain(craft, *bodies):
    """Add one chain of bodies; return it and its last body's inertial state."""
    chain = spinningBodyNDOFStateEffector.SpinningBodyNDOFStateEffector()
    for body in bodies:
        chain.addSpinningBody(body)
    craft.addStateEffector(chain)
    return chain, chain.spinningBodyConfigLogOutMsgs[len(bodies) - 1].recorder()


def test_thruster_on_a_hinged_body_is_placed_from_the_hinge() -> None:
    craft = make_craft()
    chain, _ = add_chain(craft, make_body(hinge_m=1.0, arm_m=0.5))
    lock = messaging.ArrayEffectorLockMsg().write(
        messaging.ArrayEffectorLockMsgPayload(effectorLockFlag=[1])
    )
    chain.motorLockInMsg.subscribeTo(lock)
    thrusters, command = make_thruster(chain, direction=(0, 1, 0), segment=(1,))
    command.write(messaging.THRArrayOnTimeCmdMsgPayload(OnTimeRequest=[10.0]))
    fly(make_simulation(0.01, thrusters, chain, craft), 1.0)
    center = OUTER_KG * 1.5 / (MASS_KG + OUTER_KG)
    inertia = (
        INERTIA[2, 2]
        + OUTER_INERTIA[2, 2]
        + MASS_KG * center**2
        + OUTER_KG * (1.5 - center) ** 2
    )
    # Placed from the center of mass, the 1 N would act at 1.5 m, not 1 m.
    assert state_of(craft).omega_BN_B[2] == pytest.approx((1.0 - center) / inertia)


def test_initial_state_is_for_the_center_of_mass_of_everything() -> None:
    craft = make_craft(
        r_CN_NInit=[7.0, 0.0, 0.0],
        v_CN_NInit=[0.0, 3.0, 0.0],
        omega_BN_BInit=[0.0, 0.0, 0.1],
    )
    chain, _ = add_chain(craft, make_body(hinge_m=1.0, arm_m=0.5))
    fly(make_simulation(0.1, chain, craft), 0.0)
    offset = OUTER_KG * 1.5 / (MASS_KG + OUTER_KG)
    assert state_of(craft).r_BN_N[0] == pytest.approx(7.0 - offset)
    assert state_of(craft).v_BN_N[1] == pytest.approx(3.0 - 0.1 * offset)


def test_massless_bodies_make_a_joint_of_three_axes() -> None:
    rate = np.array([0.01, -0.02, 0.03])
    craft = make_craft(omega_BN_BInit=rate)
    chain, outer = add_chain(
        craft,
        make_body((1.0, 0.0, 0.0), massless=True, rate=-rate[0]),
        make_body((0.0, 1.0, 0.0), massless=True, rate=-rate[1]),
        make_body((0.0, 0.0, 1.0), rate=-rate[2]),
    )
    fly(make_simulation(0.1, chain, craft, outer), 30.0)
    # Hinged freely at its center of mass, the body stays still as the hub turns.
    assert np.linalg.norm(state_of(craft).sigma_BN) > 0.2
    assert np.linalg.norm(outer.sigma_BN[-1]) < 1e-10


def test_the_last_body_of_a_chain_needs_mass() -> None:
    craft = make_craft()
    chain, _ = add_chain(craft, make_body(), make_body(massless=True))
    with pytest.raises(bskLogging.BasiliskError, match="last element"):
        make_simulation(0.1, chain, craft)


@pytest.mark.parametrize("with_gradient", [False, True])
def test_gravity_never_turns_a_hinged_body_itself(with_gradient) -> None:
    radius, hub_inertia, arm = 7e6, 5.0, 10.0
    bodies = simIncludeGravBody.gravBodyFactory()
    earth = bodies.createEarth()
    earth.isCentralBody = True
    craft = make_craft(
        inertia=np.eye(3) * hub_inertia,
        r_CN_NInit=[radius / np.sqrt(2), radius / np.sqrt(2), 0.0],
    )
    bodies.addBodiesTo(craft)
    chain, outer = add_chain(craft, make_body(arm_m=arm))
    effectors = [chain]
    if with_gradient:
        gradient = GravityGradientEffector.GravityGradientEffector()
        gradient.addPlanetName(earth.planetName)
        craft.addDynamicEffector(gradient)
        effectors.append(gradient)
    fly(make_simulation(0.1, *effectors, craft, outer), 1.0)
    # The arm is 45 degrees from vertical, so real gravity turns the outer body.
    reduced_mass = MASS_KG * OUTER_KG / (MASS_KG + OUTER_KG)
    difference = OUTER_INERTIA[1, 1] - OUTER_INERTIA[0, 0] + reduced_mass * arm**2
    torque = 1.5 * earth.mu / radius**3 * difference
    expected = torque / hub_inertia if with_gradient else 0.0
    assert state_of(craft).omega_BN_B[2] == pytest.approx(expected, rel=1e-3)
    assert abs(outer.omega_BN_B[-1][2]) < 1e-6 * torque


def fly_winged_stack(stiffness=None, count=3):
    """Twist the first of some stacked bodies; return every wing's hinge angle.

    Without a stiffness, the stacked bodies are one rigid hub.
    """
    heights = np.arange(count) - (count - 1) / 2
    if stiffness is None:
        spread = MASS_KG * np.sum(heights**2) * np.diag([1.0, 0.0, 1.0])
        hubs = [make_craft(count * MASS_KG, count * INERTIA + spread)]
    else:
        hubs = [make_craft(r_CN_NInit=[0.0, height, 0.0]) for height in heights]
    wings, joints = [], []
    for place, height in enumerate(heights):
        hub, along = (hubs[0], height) if stiffness is None else (hubs[place], 0.0)
        for side in (1.0, -1.0):
            wing = make_body((0.0, 1.0, 0.0), arm_m=side / 2)
            wing.setR_SP_P([side, along, 0.0])
            wings.append(add_chain(hub, wing)[0])
    for lower, upper in pairwise(hubs):
        joint = constraintDynamicEffector.ConstraintDynamicEffector()
        joint.setR_P1B1_B1([0.0, 0.5, 0.0])
        joint.setR_P2B2_B2([0.0, -0.5, 0.0])
        joint.setR_P2P1_B1Init([0.0, 0.0, 0.0])
        joint.setK_d(50.0 * stiffness)
        joint.setC_d(0.5 * stiffness)
        joint.setK_a(stiffness)
        joint.setC_a(0.1 * stiffness)
        lower.addDynamicEffector(joint)
        upper.addDynamicEffector(joint)
        hubs[0].syncDynamicsIntegration(upper)
        joints.append(joint)
    twist = extForceTorque.ExtForceTorque()
    twist.extTorquePntB_B = [0.0, 1.0, 0.0]
    hubs[0].addDynamicEffector(twist)
    angles = [wing.spinningBodyOutMsgs[0].recorder() for wing in wings]
    fly(make_simulation(0.002, *wings, twist, *hubs, *joints, *angles), 2.0)
    return np.array([angle.theta[-1] for angle in angles])


def test_joined_spacecraft_make_a_stack_of_winged_bodies() -> None:
    rigid = fly_winged_stack()
    soft, stiff = (fly_winged_stack(gain) - rigid for gain in (4000.0, 8000.0))
    # Stiffer joints approach the rigid stack, so every wing hangs on its own hub.
    assert np.abs(rigid).min() > 0.02
    assert np.abs(stiff).max() == pytest.approx(np.abs(soft).max() / 2, rel=0.1)


def test_only_prescribed_motion_takes_other_state_effectors() -> None:
    names = [
        module.name
        for module in pkgutil.iter_modules(simulation_package.__path__)
        if module.name.endswith("StateEffector") and module.name[0] != "_"
    ]
    assert "spinningBodyNDOFStateEffector" in names
    carriers = [
        name
        for name in names
        for kind in vars(import_module(f"Basilisk.simulation.{name}")).values()
        if hasattr(kind, "addStateEffector")
    ]
    assert carriers == ["prescribedMotionStateEffector"]


# Control and attitude


def feedback_torque(duration_s, integral_gain):
    sigma, gain, damping = 0.01, 2.0, 3.0
    control = mrpFeedback.mrpFeedback()
    control.K, control.P, control.Ki = gain, damping, integral_gain
    control.integralLimit = 1e3
    control.vehConfigInMsg.subscribeTo(
        messaging.VehicleConfigMsg().write(
            messaging.VehicleConfigMsgPayload(ISCPntB_B=INERTIA.ravel().tolist())
        )
    )
    control.guidInMsg.subscribeTo(
        messaging.AttGuidMsg().write(
            messaging.AttGuidMsgPayload(sigma_BR=[sigma, 0.0, 0.0])
        )
    )
    fly(make_simulation(1.0, control), duration_s)
    return control.cmdTorqueOutMsg.read().torqueRequestBody[0]


def test_mrp_feedback_gains_act_on_a_quarter_of_the_angle() -> None:
    angle = 4 * np.arctan(0.01)
    assert feedback_torque(1.0, -1.0) == pytest.approx(-2.0 / 4 * angle, rel=1e-3)
    grown = feedback_torque(11.0, 0.1) - feedback_torque(1.0, 0.1)
    assert grown == pytest.approx(-3.0 * 0.1 * 2.0 * 0.01 * 10.0)


def test_recorded_mrps_jump_past_half_a_turn() -> None:
    craft = make_craft(omega_BN_BInit=[0.0, 0.0, 0.5])
    simulation = make_simulation(0.1, craft)
    fly(simulation, 6.2)
    before = state_of(craft)
    fly(simulation, 6.4)
    after = state_of(craft)
    assert before.sigma_BN[2] > 0.9
    assert after.sigma_BN[2] < -0.9
    assert angle_deg(before, after) == pytest.approx(np.degrees(0.1))


# Sunlight


@pytest.mark.parametrize("model", ["facets", "cannonball"])
def test_sunlight_models_share_a_solar_flux(model) -> None:
    sun = messaging.SpicePlanetStateMsg().write(
        messaging.SpicePlanetStateMsgPayload(PositionVector=[AU_M, 0.0, 0.0])
    )
    craft = make_craft()
    if model == "facets":
        light = facetSRPDynamicEffector.FacetSRPDynamicEffector()
        light.setNumFacets(1)
        light.addFacet(
            1.0, np.eye(3).tolist(), [1.0, 0.0, 0.0], [0.0] * 3, [0.0] * 3, 0.0, 0.0
        )
        light.sunInMsg.subscribeTo(sun)
    else:
        light = radiationPressure.RadiationPressure()
        light.setUseCannonballModel()
        light.area, light.coefficientReflection = 1.0, 1.0
        light.sunEphmInMsg.subscribeTo(sun)
    craft.addDynamicEffector(light)
    fly(make_simulation(1.0, light, craft), 1.0)
    force = -state_of(craft).v_BN_N[0] * MASS_KG
    assert force * LIGHT_M_S == pytest.approx(1361.0, rel=1e-6)


def fly_into_shadow(step_s, *, midpoint=False, shadow_first=True):
    """Coast into Earth's shadow; return the speed sunlight gave and the entry time."""
    sun = messaging.SpicePlanetStateMsg().write(
        messaging.SpicePlanetStateMsgPayload(PositionVector=[AU_M, 0.0, 0.0])
    )
    earth = messaging.SpicePlanetStateMsg().write(
        messaging.SpicePlanetStateMsgPayload(
            PlanetName="earth", J20002Pfix=np.eye(3).tolist()
        )
    )
    craft = make_craft(r_CN_NInit=[-7e6, 6.56e6, 0.0], v_CN_NInit=[0.0, -7500.0, 0.0])
    shadow = eclipse.Eclipse()
    shadow.sunInMsg.subscribeTo(sun)
    shadow.addPlanetToModel(earth)
    shadow.addSpacecraftToModel(craft.scStateOutMsg)
    shadow.setExtrapolateScStateToStepMidpoint(midpoint)
    recorder = shadow.eclipseOutMsgs[0].recorder()
    light = radiationPressure.RadiationPressure()
    light.setUseCannonballModel()
    light.area, light.coefficientReflection = 1e4, 1.0
    light.sunEphmInMsg.subscribeTo(sun)
    light.sunEclipseInMsg.subscribeTo(shadow.eclipseOutMsgs[0])
    craft.addDynamicEffector(light)
    order = (shadow, light, craft) if shadow_first else (light, craft, shadow)
    fly(make_simulation(step_s, *order, recorder), 60.0)
    # The light falls all the way through entry, so half of it marks one time.
    entry_s = np.interp(
        -0.5, -np.array(recorder.illuminationFactor), recorder.times() * 1e-9
    )
    return SimpleNamespace(speed=-state_of(craft).v_BN_N[0], entry_s=entry_s)


def test_a_held_shadow_converges_in_proportion_to_the_step() -> None:
    reference = fly_into_shadow(0.05).speed
    coarse, fine = (fly_into_shadow(step).speed - reference for step in (4.0, 2.0))
    assert coarse / fine == pytest.approx(2.0, rel=0.1)


@pytest.mark.parametrize(
    ("order", "steps_late"),
    [
        ({"midpoint": False}, 1.0),
        ({"midpoint": True}, 0.5),
        ({"shadow_first": False}, 0.0),
    ],
)
def test_a_model_before_the_spacecraft_records_shadow_late(order, steps_late) -> None:
    truth = fly_into_shadow(0.05, shadow_first=False).entry_s
    late_s = fly_into_shadow(2.0, **order).entry_s - truth
    assert late_s == pytest.approx(2.0 * steps_late, abs=0.02)
