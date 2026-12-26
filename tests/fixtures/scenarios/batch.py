"""Cases for `bsk batch`; BATCH_TEST_SHIFT moves one value of the first."""

import os
import time
from pathlib import Path

import numpy as np


def steady():
    print("steady case")
    Path(os.environ["BSK_ARTIFACTS_DIR"], "notes.txt").write_text("kept\n")
    shift = float(os.environ.get("BATCH_TEST_SHIFT", 0.0))
    return {"position_m": np.array([7.0e6, shift]), "samples": np.int64(3)}


def broken():
    raise RuntimeError("intentional case failure")


def basilisk_tools_batch():
    return {
        "steady": steady,
        "broken": broken,
        "not-a-number": lambda: {"rate": float("nan")},
        "slow": lambda: time.sleep(60),
    }
