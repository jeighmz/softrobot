"""MAP-Elites over block count and branching nodes, checkpointed once per batch."""
import json
import math
import random
import secrets
from pathlib import Path

from .genome import Block, adapt, category, offspring, random_body
from .physics import SETTINGS
from .goals import SCORING, objective

RUNS = Path(__file__).parent / "runs"
VERSION = 2
CONTROLLER = 2


def rank(entry):
    # Completed courses beat unfinished ties, then prefer earlier completion.
    return entry["fitness"], -(entry.get("completion") or math.inf)


def champion(run):
    return max(run["archive"].values(), key=rank)



def new_run(population=40, seed=None, goal=None):
    return dict(version=VERSION, id=secrets.token_hex(8), population=population,
                seed=secrets.randbits(32) if seed is None else seed,
                settings=SETTINGS.copy(), archive={}, history=[], goal=objective(goal),
                controller=CONTROLLER, scoring=SCORING.copy(),
                source=None)


def candidates(run, strategy="archive"):
    """Breed from the archive or deliberately seed a generation from its winner."""
    if strategy not in ("archive", "best"):
        raise ValueError("Unknown parent selection strategy")
    # Derive a separate stream for every generation, including after resume.
    rng = random.Random(f"{run['seed']}:{len(run['history'])}")
    goal = run["goal"]
    parents = [Block.decode(entry["body"]) for entry in run["archive"].values()]
    size = run["population"]

    def fresh():
        return adapt(random_body(rng), rng, goal, initialize=True)

    def mutate(parent):
        if goal["mode"] != "distance" and rng.random() < .45:
            return adapt(parent, rng, goal)
        return offspring(parent, rng)

    if not parents:
        if not run["source"]:
            return [fresh() for _ in range(size)]
        # Evaluate the original champion on the new task before admitting it
        # to this archive. No fitness, categories or history cross over.
        base = Block.decode(run["source"]["body"])
        return [base] + [adapt(base, rng, goal, initialize=True)
                         if goal["mode"] != "distance" and i % 2 else mutate(base)
                         for i in range(1, size)]
    if strategy == "best":
        best = Block.decode(champion(run)["body"])
        local = max(1, round((size - 1) * .5))
        exchange = round((size - 1) * .3)
        result = [best]
        result.extend(mutate(best) for _ in range(local))
        result.extend(offspring(best, rng, rng.choice(parents)) for _ in range(exchange))
        result.extend(fresh() for _ in range(size - len(result)))
        return result
    result = []
    for _ in range(size):
        parent = rng.choice(parents)
        result.append(offspring(parent, rng, rng.choice(parents)) if rng.random() < .25
                      else mutate(parent))
    return result


def record(run, bodies, scores):
    generation = len(run["history"]) + 1
    archive = run["archive"]
    valid = []
    for body, score in zip(bodies, scores):
        metrics = score if isinstance(score, dict) else {}
        score = metrics.get("fitness", score)
        if score is None or not math.isfinite(score):
            continue
        blocks, branches = category(body)
        key = f"{blocks}-{branches}"
        entry = dict(generation=generation, blocks=blocks, branches=branches,
                     fitness=score, body=body.encode(), completion=metrics.get("completion"), metrics=metrics)
        valid.append(entry)
        if key not in archive or rank(entry) > rank(archive[key]):
            archive[key] = entry
    if not valid:
        raise ValueError("No stable robots in this generation")
    winner = max(valid, key=rank)
    summary = dict(winner=winner, average=sum(row["fitness"] for row in valid) / len(valid),
                   categories=len(archive), rejected=len(bodies) - len(valid))
    run["history"].append(summary)
    return summary


def save(run):
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / (run["id"] + ".json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(run, allow_nan=False, separators=(",", ":")))
    tmp.replace(path)


def available():
    return [p.stem for p in sorted(RUNS.glob("*.json"), key=lambda f: f.stat().st_mtime_ns,
                                  reverse=True)]


def load(run_id):
    if run_id not in available():
        raise ValueError("Unknown run")
    run = json.loads((RUNS / (run_id + ".json")).read_text())
    if run["version"] == 1:
        run.update(version=VERSION, goal=objective(), controller=CONTROLLER,
                   scoring=SCORING.copy(), source=None)
    if (run["version"] != VERSION or run["settings"] != SETTINGS or run["id"] != run_id
            or run["scoring"] != SCORING or run["controller"] != CONTROLLER
            or objective(run["goal"]) != run["goal"]):
        raise ValueError("Incompatible checkpoint")
    return run
