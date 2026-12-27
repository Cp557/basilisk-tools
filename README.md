# Basilisk Tools

<p align="center">
  <img src="icon.svg" width="180" alt="Basilisk Tools orbit icon">
</p>

[![CI](https://github.com/Cp557/basilisk-tools/actions/workflows/ci.yml/badge.svg)](https://github.com/Cp557/basilisk-tools/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Agent-ready tooling for [AVS Basilisk](https://github.com/AVSLab/basilisk), CU
Boulder's spacecraft simulation framework. A portable skill provides domain
guidance while the `bsk` CLI inspects, runs, and verifies scenarios.

![Basilisk Tools terminal walkthrough](docs/assets/demo.gif)

An agent can produce valid Python while still getting an engineering simulation
wrong: kilometers assigned where meters are expected, an incorrect reference
frame, a missing message connection, or an unverified plot.

```mermaid
flowchart LR
    U[Engineering task] --> S[Portable Basilisk skill]
    S --> A[AI coding agent]
    A --> C[Basilisk scenario]
    C --> T[bsk CLI]
    T --> B[AVS Basilisk]
    B --> E[Telemetry + checks + artifacts]
    E --> A
```

The skill guides the agent; the CLI supplies evidence; Basilisk supplies the
simulation.

## Quick start

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/Cp557/basilisk-tools.git
cd basilisk-tools
uv sync --locked --all-groups
export BSK_SUPPORT_DATA_CACHE=.bsk/support-data
uv run bsk doctor
uv run bsk inspect examples/orbit_propagation/scenario.py
uv run bsk verify examples/orbit_propagation/scenario.py
```

The first J2 command downloads a versioned gravity file. Outputs go to `.bsk/`.

## CLI

| Command | Purpose |
| --- | --- |
| `bsk doctor` | Check Python, Basilisk, and dependencies |
| `bsk run <scenario.py>` | Execute trusted Python in a child process and preserve logs and artifacts |
| `bsk inspect <scenario.py>` | Show the structure a script builds and point out known traps in it, without running its simulation |
| `bsk verify <scenario-or-run>` | Execute or load deterministic numerical checks |
| `bsk batch <scenario.py>` | Run a scenario's cases in parallel and report what changed since a saved batch |

Use `--json` for agent-readable output. A successful run proves execution, not
physical correctness.

## Reference result: point mass vs J2

The flagship scenario propagates the same 7,000 km semi-major-axis LEO for five
hours with point-mass and degree-2 J2 Earth gravity.

<p align="center">
  <img src="docs/assets/orbit_comparison.png" width="48%" alt="Point-mass and J2 inertial orbit comparison">
  <img src="docs/assets/orbital_elements.png" width="48%" alt="Point-mass and J2 orbital-element histories">
</p>

The verified J2 nodal rate is `-8.348e-7 rad/s`, within `0.117%` of first-order
secular theory. The point-mass case holds relative Keplerian-energy drift below
`8e-11`; the J2 case holds inertial angular-momentum-z drift below `4e-11`.
See [the result interpretation](docs/orbit-results.md) for assumptions and claim
boundaries.

### Optional 3D playback

Generate verified point-mass and J2 recordings for AVS Lab's Unity-based Vizard
application:

```bash
uv run bsk run examples/orbit_propagation/vizard.py --json
```

See the [Vizard guide](docs/vizard.md) to open the registered `.bin` files.

## Agent skill

The canonical [Basilisk skill](skills/basilisk/SKILL.md) works with Codex,
Claude Code, and other Agent Skills-compatible tools. See the
[installation guide](docs/skill-installation.md).

## Project status

There are no releases: use `main`, which passes the full checks on the Basilisk
version it pins.

## Documentation

[REFERENCE.md](REFERENCE.md) is the technical reference for this repository: CLI
contracts, result models, artifacts, and verification commands. Read it before
changing the code.

[Architecture](docs/architecture.md) · [Results](docs/orbit-results.md) ·
[Demo](docs/demo.md) · [JSON examples](docs/example-output.md) ·
[Vizard](docs/vizard.md) · [Skill installation](docs/skill-installation.md) ·
[MIT license](LICENSE)

## Scope and limitations

Scenarios are trusted local code. `bsk inspect` runs a script up to its first
simulation run; its notes say what it cannot tell, and it names only traps
it is sure of. Verification requires the optional
scenario contract. V1 targets Basilisk 2.13.0 and does not
infer units, frames, telemetry, or physical correctness. Vizard is installed
separately.
