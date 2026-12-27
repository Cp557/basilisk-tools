"""An ordinary script: no contract, an effector and a recorder on no task."""

from Basilisk.simulation import extForceTorque, spacecraft
from Basilisk.utilities import SimulationBaseClass, macros


def run() -> None:
    simulation = SimulationBaseClass.SimBaseClass()
    process = simulation.CreateNewProcess("process")
    process.addTask(simulation.CreateNewTask("task", macros.sec2nano(0.5)))
    craft = spacecraft.Spacecraft()
    craft.ModelTag = "craft"
    simulation.AddModelToTask("task", craft)
    force, forgotten = extForceTorque.ExtForceTorque(), extForceTorque.ExtForceTorque()
    force.ModelTag, forgotten.ModelTag = "force", "forgotten"
    craft.addDynamicEffector(force)
    craft.addDynamicEffector(forgotten)
    simulation.AddModelToTask("task", force, 1)
    simulation.AddModelToTask("task", craft.scStateOutMsg.recorder())
    simulation.AddModelToTask("task", craft.logger("totOrbEnergy"))
    unused = craft.scStateOutMsg.recorder()
    simulation.InitializeSimulation()
    simulation.ConfigureStopTime(macros.sec2nano(100.0))
    simulation.ExecuteSimulation()
    raise RuntimeError(f"inspection must stop before this line: {unused.times()}")


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        print("the script handles its own errors:", error)
