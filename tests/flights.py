"""Small flights shared by the tests of the skill's claims."""

import numpy as np
from Basilisk.simulation import spacecraft
from Basilisk.utilities import SimulationBaseClass, macros

MASS_KG = 50.0
INERTIA = np.diag([4.0, 5.0, 6.0])


def make_craft(mass=MASS_KG, inertia=INERTIA, **initial):
    craft = spacecraft.Spacecraft()
    craft.hub.mHub = mass
    craft.hub.IHubPntBc_B = inertia.tolist()
    for name, value in initial.items():
        setattr(craft.hub, name, list(value))
    return craft


def make_simulation(step_s, *modules):
    """Schedule modules in order in one task."""
    simulation = SimulationBaseClass.SimBaseClass()
    process = simulation.CreateNewProcess("process")
    process.addTask(simulation.CreateNewTask("task", macros.sec2nano(step_s)))
    for place, module in enumerate(modules):
        simulation.AddModelToTask("task", module, 100 - place)
    simulation.InitializeSimulation()
    return simulation


def fly(simulation, until_s):
    simulation.ConfigureStopTime(macros.sec2nano(until_s))
    simulation.ExecuteSimulation()
