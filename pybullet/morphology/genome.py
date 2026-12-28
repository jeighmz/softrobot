"""Immutable, rooted body trees. Signed faces ±1, ±2, ±3 denote X, Y, Z."""
from dataclasses import asdict, dataclass, replace
import math
from typing import Optional

FACES = (-3, -2, -1, 1, 2, 3)
MAX_BLOCKS = 16
MIN_SIZE, MAX_SIZE = .08, .4
GAP = .06  # hinge diameter


@dataclass(frozen=True)
class Motor:
    axis: int
    amplitude: float
    frequency: float
    phase: float
    rest: float
    steering: float = 0.
    bias: float = 0.
    throttle: float = 0.
    tempo: float = 0.

    def target(self, time):
        return self.rest + self.amplitude * math.sin(math.tau * self.frequency * time + self.phase)


@dataclass(frozen=True)
class Block:
    size: tuple
    face: int = 0
    motor: Optional[Motor] = None
    children: tuple = ()

    def encode(self):
        return asdict(self)

    @classmethod
    def decode(cls, data):
        def parse(node, depth):
            if depth > MAX_BLOCKS:
                raise ValueError("Excessive tree depth")
            motor = Motor(**node["motor"]) if node["motor"] is not None else None
            children = tuple(parse(child, depth + 1) for child in node["children"])
            return cls(tuple(node["size"]), node["face"], motor, children)

        body = parse(data, 1)
        layout(body)
        return body


@dataclass(frozen=True)
class Part:
    block: Block
    parent: int
    center: tuple
    pivot: tuple


def layout(body, *, partial=False):
    """Validate the neutral pose and return Bullet's depth-first link order."""
    parts = []

    def visit(block, parent, center, pivot):
        if len(parts) >= MAX_BLOCKS or len(block.size) != 3 or not all(
            MIN_SIZE <= n <= MAX_SIZE for n in block.size
        ):
            raise ValueError("Invalid block count or dimensions")
        motor = block.motor
        if motor and not (
            type(motor.axis) is int and 1 <= motor.axis <= 3 and motor.axis != abs(block.face)
            and 0 <= motor.amplitude <= 1 and .2 <= motor.frequency <= 2
            and all(abs(v) <= 1 for v in (motor.steering, motor.bias, motor.throttle, motor.tempo))
            and 0 <= motor.phase <= math.tau and abs(motor.rest) <= .4
        ):
            raise ValueError("Invalid motor")
        for other in parts:
            if all(abs(a - b) < (w + h) / 2 - 1e-8 for a, b, w, h in
                   zip(center, other.center, block.size, other.block.size)):
                raise ValueError("Overlapping blocks")
        index = len(parts)
        parts.append(Part(block, parent, center, pivot))
        occupied = {-block.face}
        for child in block.children:
            face = child.face
            if type(face) is not int or face not in FACES or face in occupied:
                raise ValueError("Invalid or occupied face")
            occupied.add(face)
            axis = abs(face) - 1
            direction = 1 if face > 0 else -1
            gap = GAP if child.motor else 0
            joint = list(center)
            joint[axis] += direction * (block.size[axis] + gap) / 2
            pos = joint.copy()
            pos[axis] += direction * (child.size[axis] + gap) / 2
            visit(child, index, tuple(pos), tuple(joint))

    if body.face != 0 or body.motor:
        raise ValueError("Invalid root")
    visit(body, -1, (0., 0., 0.), (0., 0., 0.))
    if not partial and not any(part.block.motor for part in parts):
        raise ValueError("At least one powered hinge required")
    return parts


def category(body):
    parts = layout(body)
    return len(parts), sum(len(p.block.children) >= 2 for p in parts)


def _motor(rng, face):
    return Motor(rng.choice([a for a in (1, 2, 3) if a != abs(face)]),
                 rng.uniform(.25, .95), rng.uniform(.4, 1.6),
                 rng.uniform(0, math.tau), rng.uniform(-.25, .25))


def _size(rng):
    return tuple(round(rng.uniform(.09, .32), 3) for _ in range(3))


def _nodes(body):
    yield body
    for child in body.children:
        yield from _nodes(child)


def _edit(body, node, replacement):
    if body is node:
        return replacement
    return replace(body, children=tuple(_edit(c, node, replacement)
                                       for c in body.children if c is not node or replacement))


def _attach(body, rng, branch=None):
    parent, face = rng.choice(list(_nodes(body))), rng.choice(FACES)
    if branch is None:
        motor = _motor(rng, face) if not body.children or rng.random() < .75 else None
        child = Block(_size(rng), face, motor)
    else:
        motor = branch.motor
        if motor and motor.axis == abs(face):
            motor = replace(motor, axis=abs(branch.face))
        child = replace(branch, face=face, motor=motor)
    return _edit(body, parent, replace(parent, children=parent.children + (child,)))


def random_body(rng):
    body = Block(_size(rng))
    for _ in range(rng.randint(2, MAX_BLOCKS) - 1):
        for _ in range(32):
            candidate = _attach(body, rng)
            try:
                layout(candidate)
            except ValueError:
                continue
            body = candidate
            break
        else:
            break
    return body


def _vary(body, rng, donor):
    nodes = list(_nodes(body))
    node = rng.choice(nodes[1:])
    if donor is not None:
        graft = rng.choice(list(_nodes(donor))[1:])
        return _attach(_edit(body, node, None), rng, graft)
    action = rng.choice(("add", "remove", "resize", "move", "duplicate", "joint",
                         "tune", "tune", "tune", "rotate"))
    if action == "add":
        return _attach(body, rng)
    if action == "remove":
        return _edit(body, node, None)
    if action == "move":
        return _attach(_edit(body, node, None), rng, node)
    if action == "duplicate":
        return _attach(body, rng, node)
    if action in ("resize", "rotate"):
        node = rng.choice(nodes)
        size = list(node.size)
        if action == "rotate":
            rng.shuffle(size)  # axis-aligned quarter turns
        else:
            i = rng.randrange(3)
            size[i] = max(MIN_SIZE, min(MAX_SIZE, size[i] * rng.uniform(.65, 1.4)))
        return _edit(body, node, replace(node, size=tuple(size)))
    if action == "joint":
        motor = None if node.motor and rng.random() < .5 else _motor(rng, node.face)
    else:
        node = rng.choice([b for b in nodes if b.motor])
        field, sigma = rng.choice([("amplitude", .18), ("frequency", .2),
                                   ("phase", .6), ("rest", .12)])
        value = getattr(node.motor, field) + rng.gauss(0, sigma)
        motor = replace(node.motor, **{field: value % math.tau if field == "phase" else value})
    return _edit(body, node, replace(node, motor=motor))


def offspring(body, rng, donor=None):
    for _ in range(24):
        child = _vary(body, rng, donor)
        try:
            layout(child)
        except ValueError:
            continue
        if child != body:
            return child
    return body


def example():
    """A phase-shifted four-legged demo, separate from the random population."""
    def leg(side, face):
        phase = (int(side * face > 0) * math.pi + 1.4 * face) % math.tau
        return Block((.105, .25, .10), face, Motor(1, .48, 1, phase, 0),
                     (Block((.10, .105, .16), -3),))

    return Block((.34, .30, .14), children=tuple(
        Block((.115, .29, .11), side, children=(leg(side, 2), leg(side, -2)))
        for side in (1, -1)))


def adapt(body, rng, goal, *, initialize=False):
    """Mutate one applicable feedback gain or initialize a new body."""
    fields = []
    if "points" in goal:
        fields.extend(("steering", "bias"))
    if "speed" in goal:
        fields.extend(("throttle", "tempo"))
    if not fields:
        return body
    nodes = [b for b in _nodes(body) if b.motor]
    selected = rng.choice(nodes)

    def update(node):
        motor = node.motor
        if motor and initialize:
            motor = replace(motor, **{f: rng.uniform(-.35, .35) for f in fields})
        elif node is selected:
            field = rng.choice(fields)
            value = getattr(motor, field) + rng.gauss(0, .2)
            motor = replace(motor, **{field: min(1., max(-1., value))})
        return replace(node, motor=motor, children=tuple(map(update, node.children)))

    return update(body)


def course_example():
    """Walker gains from a 65-generation search on the 2 m L-turn at 0.3 m/s."""
    def leg(block, side):
        front = block.face == 2
        motor = Motor(
            axis=1, amplitude=.5764327950964498, frequency=1.2889668721295897,
            phase=(-block.motor.phase + (1 if front else -1) * .2990627237279168) % math.tau,
            rest=.07369997899537578 if front else .03794041648597122,
            steering=side * (.24154138223317742 if front else .9187759006279311),
            bias=side * (-.9974703084943172 if front else 1),
            throttle=.34176289319442515, tempo=-.39970013349637235)
        return replace(block, motor=motor)

    body = example()
    return replace(body, children=tuple(
        replace(side, children=tuple(leg(block, side.face) for block in side.children))
        for side in body.children))
