# softrobot

Physics-based robot simulation built on [PyBullet](https://pybullet.org/).
The browser simulator evolves both the **body and movement** of articulated
robots. Each robot is a tree of rigid blocks joined by fixed connections
and powered hinges. You can evolve for displacement, navigation, steady
speed, or steady speed around a course.

The original R2D2 differential-drive experiment remains available as a
separate baseline. It optimizes two wheel velocities to approach a target.

> This started as an unfinished college project (originally prototyped with
> vPython, now built on PyBullet) and is being brought to completion. The
> legacy vPython experiments are kept under [`vPython/`](vPython/) for
> reference and are not part of the maintained code.

## Repository layout

```
pybullet/
  morphology/                     # body genomes, PyBullet episodes and MAP-Elites search
  r2d2/
    browser.py                    # local server for the browser simulator
    sim-key-control.py            # interactive, keyboard-controlled R2D2 sim
    evolutionary_algorithm/       # the EA: training loop + objective function
    analysis/                     # plots of fitness and parameter evolution
    specs/                        # robot joint specifications (CSV)
  requirements.txt
web/                              # Three.js viewer and browser controls
vPython/                          # legacy vPython prototypes (unmaintained)
tests/                            # unit tests for the EA operators
```

## Local development

Requires **Python 3.9+**.

```bash
git clone https://github.com/james-worx/softrobot.git
cd softrobot

python3 -m venv .venv
source .venv/bin/activate

# Either install the package (recommended) ...
pip install -e .
# ... or just the runtime dependencies:
pip install -r pybullet/requirements.txt
```

## Running

### Using `make` (recommended)

A [`Makefile`](Makefile) wraps the common commands. Each target invokes the
repo-local `.venv` interpreter and sets `PYTHONPATH` for you, so you don't
have to keep the virtualenv activated or remember to export `PYTHONPATH`.
Run these from the **repository root**:

```bash
make web      # local browser simulator, training and replay
make sim      # interactive, keyboard-controlled R2D2 simulation (GUI window)
make train    # R2D2 training (headless), then GUI replay + plots
make test     # run the unit-test suite
make lint     # run the ruff linter
```

R2D2 training runs **headless and in parallel** (one worker process per CPU core),
printing live per-generation stats (best/avg/worst fitness, time per
generation, and ETA). Tune it with make variables:

```bash
make train WORKERS=4         # cap fitness evaluation at 4 worker processes
make train WORKERS=1         # evaluate sequentially (no multiprocessing)
make train GENERATIONS=20    # evolve for more generations
make train POPULATION=40     # larger population (fresh runs only)
```

`make sim` opens a GUI window for the whole session, and `make train` opens
one for the final best-solution replay plus the analysis plots — so run them
on a local desktop session rather than over a plain SSH connection.

### Browser simulator

With the Python dependencies installed and Node.js with npm available, run
`make web` from the repository root. Open [http://127.0.0.1:8000](http://127.0.0.1:8000)
in a browser with WebGL 2. For an existing virtual environment, run
`.venv/bin/python -m pip install -e .` once to install the new server dependency.
The first launch installs Three.js locally. Use `make web PORT=8080` to change
the port. Stop the server with Ctrl+C.

PyBullet runs headlessly on your machine. Each tab has its own simulation,
with the browser rendering the robot's link poses and live telemetry. Drag to
orbit, scroll to zoom, or select **Top** for an overhead view.

#### Evolving new bodies

1. Select **New experiment**, choose an **Objective** and click **Start
   evolution**. The defaults are 50 generations and 40 robots per generation.
   For a quick run, try 5 generations. **Random bodies** starts a fresh
   population. The walker on screen is a preview.
2. Watch the current generation winner. The chart shows the best and mean
   fitness of each generation. The record is the best across the run.
3. Open **Explorer** to replay category champions or generation winners
   and inspect each block's dimensions. Browsing keeps your selected replay
   on screen while training continues. Return to **Evolution** for progress
   and cancellation. Pause and Reset control playback only.
4. Each completed generation is saved atomically in a versioned JSON file
   under `pybullet/morphology/runs/`. Cancelling or leaving the page discards
   unfinished work. Reload to view the latest run, or select any saved run
   and **Resume evolution** for additional generations at the same population size.
   For a saved run, **Start from the best robot** preserves the overall
   champion, uses it for roughly half the new candidates, exchanges branches
   with other archive designs for about 30%, and fills the remaining slots
   with new random bodies. **Explore all body categories** keeps uniform
   parent selection across the archive.

To change the goal, choose **New goal from champion** or select a saved
champion under **Start with** in a new experiment. The new run evaluates
the copied champion and its variants from scratch. The original archive
and history stay intact. Each run keeps its own goal, course coordinates,
scoring rules and controller version. Older checkpoints open as distance
experiments and upgrade when another generation is saved.

#### Courses and speed

For a working example, choose **New experiment**, **Course demo** and
**Navigation + speed**. Leave **L-turn** and **0.30 m/s** selected. The
preview runs a gait evolved for that course. Select **Top** to see the
whole route. The orange waypoint is next, green ones are complete, and
the dashed line on the speed chart marks the target. You can replay the
demo without starting training.

Choose **Straight**, **L-turn**, **Zigzag** or **Square** for a course
with 2 m legs. In **Edit course**, click to add points, drag to move them,
and use the list to reorder or delete them. Place 1–32 waypoints, at least
0.5 m apart in sequence, starting from the green origin. **Use once**
applies the draft. **Save course** makes a named preset available in this
browser on the same host and port. The time estimate assumes ideal travel
at the target speed. A long route may exceed the 27.1 s trial limit.

Each trial starts after one second of passive settling and runs for up
to 6,500 steps at 240 Hz. All measurements use the horizontal position of
the robot's mass-weighted center.

| Objective | Fitness |
| --- | --- |
| Distance | Straight-line displacement in metres in any direction. Returning to the start scores zero. |
| Navigation | Best progress toward the ordered waypoints as a percentage, divided by one plus the mean deviation in metres from the active segment. |
| Constant speed | 100 × (1 − RMS speed error / target speed), with a minimum of zero. Direction is unrestricted. |
| Navigation + speed | Weighted geometric mean of navigation (60%) and speed (40%). Speed is scored through turns. A zero in either component gives zero overall. |

Only the next waypoint counts. Crossing its 0.25 m radius advances the
target. Reaching the final one ends the trial. Faster completion breaks
fitness ties. Speed uses displacement over a rolling half-second, sampled
at 20 Hz. The first second of movement is excluded from the speed score.
The controller uses the same samples to adjust joint commands according
to the heading and speed errors relevant to the chosen objective. Heading
starts along +Y and follows the direction of travel.

#### Body and controller evolution

Bodies contain 2–16 blocks, each 8–40 cm along each axis. A child attaches
at a parent face, with at least one powered hinge in every body. Orange
axles mark powered joints. Each motor follows a sinusoidal angle target
with evolved frequency, amplitude, phase and resting angle. Offspring
can inherit a branch from another robot, change the tree, resize or rotate
blocks, change joints or tune motor parameters. The generator checks the
neutral pose for intersecting blocks.

MAP-Elites groups bodies by block count and number of forks (blocks with
two or more children). It keeps the highest-scoring robot in each occupied
category. Each checkpoint stores the
archive, generation winners and statistics, seed, and simulation settings.

#### R2D2 baseline

Select **R2D2** or visit [the legacy simulator](http://127.0.0.1:8000/r2d2).
Its saved populations remain separate.

* **Manual** — hold the arrow keys to drive and steer. Hold Space to open
  the gripper. The on-screen buttons also support mouse and touch input.
* **Replay** — evaluate the latest saved population and replay its best
  candidate for the same 6,500 steps used in training. With no saved
  population, this plays a straight-drive demo.
* **Train** — choose a generation count and start training. The server uses
  up to four workers and resumes the latest compatible population, starting
  with 20 candidates on a fresh run. Completed runs share the desktop
  trainer's `trained_models/` directory and automatically start a replay.
  Cancel before completion to discard the run.

### Running the scripts directly

If you'd rather not use `make`, run the scripts yourself from the
`pybullet/` directory so the `r2d2` package resolves. Make sure the `.venv`
is active first (`source .venv/bin/activate`):

```bash
cd pybullet
```

#### Interactive simulation

```bash
python3 r2d2/sim-key-control.py
```

Opens a GUI window. Drive R2D2 with the arrow keys (up/down for velocity,
left/right to turn) and toggle the gripper with the space bar.

#### Evolutionary-algorithm training

```bash
export PYTHONPATH=$(pwd)
python3 r2d2/evolutionary_algorithm/main.py [--workers N] [--generations N] [--population N]
```

The algorithm evolves a population of two-gene candidates (left- and
right-side wheel velocities) to minimise the distance between R2D2 and a
target placed directly ahead of it. Fitness
evaluation runs headless (PyBullet `DIRECT`) and is parallelised across worker
processes — pass `--workers` (default: all CPU cores), `--generations`
(default: 10) and `--population` (default: 20); see `--help`. Training
artifacts (final population, fitness history, best generation) are written to
`r2d2/evolutionary_algorithm/trained_models/` and are git-ignored; a later run
automatically resumes from the most recent saved population if one is present.

After training, the run plots fitness evolution and per-parameter evolution
(via the modules in `r2d2/analysis/`) and replays the best solution.

#### Live telemetry HUD

The best-solution replay hides PyBullet's default preview panels (the RGB,
depth and segmentation tiles, which are not useful here) and overlays live
locomotion telemetry that tracks the robot:

* **path travelled** – ground distance covered,
* **displacement** – straight-line distance from the start,
* **speed** – current (and peak) horizontal speed,
* **to target** – distance remaining to the goal, and
* **fitness** – the score the evolutionary algorithm optimises.

The path taken is traced on the ground and the camera follows the robot. The
per-parameter charts are drawn as a single gridded figure with one labelled
subplot per drive side (left/right wheels), instead of one pop-up window per
parameter.

## Development workflow

```bash
pip install -e ".[dev]"   # installs ruff + pytest

ruff check .              # lint  (or: make lint)
pytest -q                 # run the test suite  (or: make test)
```

The same two checks run in CI on every pull request and push to `master`
(`.github/workflows/ci.yml`).

## Releases

Releases are automated with
[python-semantic-release](https://python-semantic-release.readthedocs.io/).
On every push to `master`, commits are analysed: the version in
`pyproject.toml` is bumped, `CHANGELOG.md` is updated, and a tagged GitHub
Release is published. This only works if commits follow the conventions in
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

Released under the [MIT License](LICENSE).
