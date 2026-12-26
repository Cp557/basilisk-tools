"""Cases for `bsk batch`; BATCH_TEST_SHIFT moves one value of the first."""

import os
import sys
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


def logged_error():
    """Log through Basilisk, as a module does for an unconnected input."""
    from Basilisk.architecture import bskLogging

    logger = bskLogging.BSKLogger()
    logger.bskLog(bskLogging.BSK_WARNING, "intentional warning")
    logger.bskLog(bskLogging.BSK_ERROR, "intentional Basilisk error")


def crash():
    print("last words", file=sys.stderr, flush=True)
    os.abort()


def basilisk_tools_batch():
    return {
        "steady": steady,
        "broken": broken,
        "not-a-number": lambda: {"rate": float("nan")},
        "logged-error": logged_error,
        "crash": crash,
        "no-values": lambda: None,
        "slow": lambda: time.sleep(60),
    }
