"""Shared fixed-step physics for search and interactive playback."""
import math

import pybullet as p
import pybullet_data
from pybullet_utils.bullet_client import BulletClient

from .genome import layout
from .goals import RATE, Tracker, objective

HZ = 240
STEPS = 6500
DENSITY = 100  # kg/m³
TORQUE = 3.0  # N·m
FRICTION = .85
SETTINGS = dict(hz=HZ, steps=STEPS, settle=HZ, density=DENSITY,
                torque=TORQUE, friction=FRICTION, gravity=-9.8)
IDENTITY = (0, 0, 0, 1)


def difference(a, b):
    return tuple(x - y for x, y in zip(a, b))


def weighted_center(vectors, masses):
    total = sum(masses)
    return tuple(sum(v[i] * m for v, m in zip(vectors, masses)) / total for i in range(3))


class Episode:
    def __init__(self, client, body, goal=None):
        self.client = c = client
        self.parts = parts = layout(body)
        self.masses = [math.prod(part.block.size) * DENSITY for part in parts]
        c.resetSimulation()
        c.setTimeStep(1 / HZ)
        c.setGravity(0, 0, SETTINGS["gravity"])
        c.setAdditionalSearchPath(pybullet_data.getDataPath())
        plane = c.loadURDF("plane.urdf")
        c.changeDynamics(plane, -1, lateralFriction=FRICTION)
        self.motors = {i - 1: part.block.motor for i, part in enumerate(parts) if part.block.motor}
        # Link frames live at the hinge. The inertial and collision frames
        # both live at the center of the block, including for nested links.
        offsets = [difference(part.center, part.pivot) for part in parts]
        shapes = [
            c.createCollisionShape(p.GEOM_BOX, halfExtents=[n / 2 for n in part.block.size],
                                   collisionFramePosition=offset)
            for part, offset in zip(parts, offsets)
        ]
        height = .005 - min(part.center[2] - part.block.size[2] / 2 for part in parts)
        links = parts[1:]
        self.robot = c.createMultiBody(
            baseMass=self.masses[0], baseCollisionShapeIndex=shapes[0],
            basePosition=(0, 0, height),
            linkMasses=self.masses[1:], linkCollisionShapeIndices=shapes[1:],
            linkVisualShapeIndices=[-1] * len(links),
            linkPositions=[difference(part.pivot, parts[part.parent].pivot) for part in links],
            linkOrientations=[IDENTITY] * len(links),
            linkInertialFramePositions=offsets[1:],
            linkInertialFrameOrientations=[IDENTITY] * len(links),
            linkParentIndices=[part.parent for part in links],
            linkJointTypes=[p.JOINT_REVOLUTE if part.block.motor else p.JOINT_FIXED
                            for part in links],
            linkJointAxis=[tuple(int(part.block.motor.axis == a) for a in (1, 2, 3))
                           if part.block.motor else (0, 0, 0) for part in links],
            flags=p.URDF_USE_SELF_COLLISION | p.URDF_USE_SELF_COLLISION_EXCLUDE_PARENT,
        )
        for index in range(-1, len(links)):
            c.changeDynamics(self.robot, index, lateralFriction=FRICTION)
        for index in self.motors:
            c.changeDynamics(self.robot, index, jointLowerLimit=-1.4, jointUpperLimit=1.4,
                             maxJointVelocity=14, jointDamping=.04)
            c.setJointMotorControl2(self.robot, index, p.VELOCITY_CONTROL, force=0)
        self._step = c.stepSimulation
        self._drive = c.setJointMotorControlArray
        self._indices = list(self.motors)
        self._forces = [TORQUE] * len(self.motors)
        for _ in range(HZ):
            self._step()
        self.steps = 0
        self.start = self.previous = self.sample()[0]
        self.path = self.peak = 0.
        self.goal = objective(goal)
        self.tracker = Tracker(self.goal) if self.goal["mode"] != "distance" else None
        self.phases = [m.phase for m in self.motors.values()]
        if self.tracker:
            self.feedback()

    def feedback(self):
        # Integrate frequency changes without a phase jump. Only joint targets
        # change, with all locomotion produced through physics and ground contact.
        turn, pace = self.tracker.turn, self.tracker.pace
        self.commands = []
        for motor in self.motors.values():
            amplitude = motor.amplitude * (1 + turn * motor.steering + pace * motor.throttle)
            rest = motor.rest + .5 * turn * motor.bias
            frequency = motor.frequency * (1 + pace * motor.tempo)
            self.commands.append((min(1., max(0., amplitude)), rest,
                                  math.tau * min(2., max(.2, frequency)) / HZ))

    def targets(self):
        if not self.tracker:
            return [m.target(self.steps / HZ) for m in self.motors.values()]
        result = []
        for i, (amplitude, rest, increment) in enumerate(self.commands):
            target = rest + amplitude * math.sin(self.phases[i])
            self.phases[i] += increment
            result.append(min(1.4, max(-1.4, target)))
        return result

    def sample(self):
        c = self.client
        states = c.getLinkStates(self.robot, range(len(self.parts) - 1),
                                 computeLinkVelocity=True, computeForwardKinematics=True)
        poses = [c.getBasePositionAndOrientation(self.robot)] + [s[:2] for s in states]
        velocities = [c.getBaseVelocity(self.robot)[0]] + [s[6] for s in states]
        if any(not math.isfinite(x) or abs(x) > 50 for v in velocities for x in v) or any(
            not math.isfinite(x) for pose in poses for vector in pose for x in vector
        ):
            raise ValueError("Unstable body")
        return (weighted_center([pos for pos, _ in poses], self.masses),
                weighted_center(velocities, self.masses), poses)

    def advance(self, count):
        end = min(STEPS, self.steps + count)
        while self.steps < end and not (self.tracker and self.tracker.complete):
            self._drive(self.robot, self._indices, p.POSITION_CONTROL, forces=self._forces,
                        targetPositions=self.targets())
            self._step()
            self.steps += 1
            if self.tracker and self.steps % (HZ // RATE) == 0:
                pos = self.sample()[0]
                self.tracker.update(difference(pos, self.start)[:2])
                self.feedback()
            elif self.steps % 60 == 0:
                self.sample()

    def frame(self):
        position, velocity, poses = self.sample()
        distance = math.dist(position[:2], self.start[:2])
        if self.tracker:
            metrics = self.tracker.metrics()
            return dict(poses=poses, center=position, origin=self.start, peak=self.tracker.peak,
                        time=self.steps / HZ, finished=self.steps == STEPS or self.tracker.complete,
                        metrics=dict(metrics, displacement=distance))
        self.path += math.dist(position[:2], self.previous[:2])
        self.previous = position
        speed = math.hypot(*velocity[:2])
        self.peak = max(self.peak, speed)
        return dict(poses=poses, center=position, peak=self.peak, time=self.steps / HZ,
                    finished=self.steps == STEPS, metrics=dict(speed=speed, displacement=distance,
                    path_distance=self.path, fitness=distance))


_worker = None


def evaluate(body, goal=None):
    """One isolated DIRECT client per process. Invalid bodies never enter the archive."""
    global _worker
    if _worker is None:
        _worker = BulletClient(connection_mode=p.DIRECT)
    try:
        episode = Episode(_worker, body, goal)
        episode.advance(STEPS)
        metrics = episode.frame()["metrics"]
        if episode.tracker:
            return dict(metrics, completion=episode.steps if episode.tracker.complete else None)
        return metrics["fitness"]
    except (ValueError, p.error, OverflowError):
        return None
