"""
MechArm — A Robotic Tool-Use Manipulation Simulation Environment.

Models a 7-DOF Franka Emika Panda robot arm with a parallel gripper
operating on a tabletop workspace with graspable tools and workpieces.
"""

import math
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants & Reference Data
# ---------------------------------------------------------------------------

HOME_POSE: List[float] = [0.0, -0.785, 0.0, -2.356, 0.0, 1.571, 0.785]

HOME_EE_POSITION: List[float] = [0.3, 0.0, 0.5]
HOME_EE_ORIENTATION: List[float] = [1.0, 0.0, 0.0, 0.0]

# Joint limits: (lower_rad, upper_rad, max_velocity_rad_s, max_effort_nm)
JOINT_LIMITS: List[tuple] = [
    (-2.8973, 2.8973, 2.175, 87.0),
    (-1.7628, 1.7628, 2.175, 87.0),
    (-2.8973, 2.8973, 2.175, 87.0),
    (-3.0718, -0.0698, 2.175, 87.0),
    (-2.8973, 2.8973, 2.610, 12.0),
    (-0.0175, 3.7525, 2.610, 12.0),
    (-2.8973, 2.8973, 2.610, 12.0),
]

MAX_GRIPPER_WIDTH: float = 0.08  # metres
GRIPPER_FORCE_MAX: float = 140.0  # N
GRIPPER_SPEED_MAX: float = 0.05  # m/s per finger

REFERENCE_TOOLS: Dict[str, dict] = {
    "wrench_01":      {"name": "Wrench",             "mass_kg": 0.30, "category": "turning", "grasp_width_m": 0.010},
    "screwdriver_01": {"name": "Screwdriver",        "mass_kg": 0.15, "category": "turning", "grasp_width_m": 0.008},
    "screwdriver_02": {"name": "Screwdriver (Phillips)", "mass_kg": 0.15, "category": "turning", "grasp_width_m": 0.008},
    "hammer_01":      {"name": "Hammer",             "mass_kg": 0.50, "category": "striking", "grasp_width_m": 0.015},
    "pliers_01":      {"name": "Pliers",             "mass_kg": 0.20, "category": "gripping", "grasp_width_m": 0.015},
    "mallet_01":      {"name": "Mallet",             "mass_kg": 0.40, "category": "striking", "grasp_width_m": 0.020},
    "hex_key_01":     {"name": "Hex Key (5mm)",      "mass_kg": 0.03, "category": "turning", "grasp_width_m": 0.005},
    "spatula_01":     {"name": "Spatula",            "mass_kg": 0.08, "category": "prying",  "grasp_width_m": 0.003},
    "tweezers_01":    {"name": "Tweezers",           "mass_kg": 0.01, "category": "gripping","grasp_width_m": 0.002},
    "file_01":        {"name": "File",               "mass_kg": 0.12, "category": "prying",  "grasp_width_m": 0.008},
}

REFERENCE_WORKPIECES: Dict[str, dict] = {
    "peg_01":         {"name": "Round Peg",       "mass_kg": 0.05,  "grasp_width_m": 0.020},
    "peg_02":         {"name": "Square Peg",      "mass_kg": 0.06,  "grasp_width_m": 0.020},
    "block_01":       {"name": "Block (small)",   "mass_kg": 0.08,  "grasp_width_m": 0.040},
    "block_02":       {"name": "Block (large)",   "mass_kg": 0.15,  "grasp_width_m": 0.040},
    "bolt_01":        {"name": "Bolt (M8)",       "mass_kg": 0.02,  "grasp_width_m": 0.008},
    "nut_01":         {"name": "Nut (M8)",        "mass_kg": 0.01,  "grasp_width_m": 0.012},
    "washer_01":      {"name": "Washer (M8)",     "mass_kg": 0.005, "grasp_width_m": 0.008},
    "nail_01":        {"name": "Nail",            "mass_kg": 0.003, "grasp_width_m": 0.002},
    "hole_block_01":  {"name": "Hole Block",      "mass_kg": 0.20,  "grasp_width_m": 0.040},
    "plate_01":       {"name": "Base Plate",      "mass_kg": 0.30,  "grasp_width_m": 0.010},
}

BUILT_IN_TASKS: Dict[str, dict] = {
    "pick_and_place": {
        "description": "Grasp block_01 and place at target position on plate_01",
        "target_object_ids": ["block_01"],
        "goal_poses": {
            "block_01": {"position": [0.55, 0.0, 0.04], "orientation": [1.0, 0.0, 0.0, 0.0]}
        },
        "success_conditions": {
            "block_01_at_goal": {
                "type": "pose_match",
                "object_id": "block_01",
                "position_tolerance": 0.02,
                "orientation_tolerance_deg": 5.0
            }
        }
    },
    "peg_in_hole": {
        "description": "Insert peg_01 into hole_block_01's through-hole",
        "target_object_ids": ["peg_01", "hole_block_01"],
        "goal_poses": {},
        "success_conditions": {
            "peg_inserted": {
                "type": "peg_in_hole",
                "peg_id": "peg_01",
                "hole_id": "hole_block_01"
            }
        }
    },
    "tool_use_screw": {
        "description": "Use screwdriver_01 to fasten bolt_01 into nut_01",
        "target_object_ids": ["bolt_01", "nut_01", "screwdriver_01"],
        "goal_poses": {},
        "success_conditions": {
            "bolt_fastened": {
                "type": "bolt_fastened",
                "bolt_id": "bolt_01",
                "tool_id": "screwdriver_01"
            }
        }
    },
    "stack_blocks": {
        "description": "Place block_01 on top of block_02",
        "target_object_ids": ["block_01", "block_02"],
        "goal_poses": {},
        "success_conditions": {
            "blocks_stacked": {
                "type": "stacked",
                "top_id": "block_01",
                "bottom_id": "block_02"
            }
        }
    },
    "hammer_nail": {
        "description": "Use hammer_01 to drive nail_01 into hole_block_01",
        "target_object_ids": ["nail_01", "hammer_01", "hole_block_01"],
        "goal_poses": {},
        "success_conditions": {
            "nail_driven": {
                "type": "nail_flush",
                "nail_id": "nail_01",
                "tool_id": "hammer_01",
                "surface_id": "hole_block_01"
            }
        }
    },
}

MAX_REACH_M: float = 0.855  # spherical reach from robot base


# ---------------------------------------------------------------------------
# Helper: initial poses for tools / workpieces
# ---------------------------------------------------------------------------

def _make_pose(x: float, y: float, z: float,
               qw: float = 1.0, qx: float = 0.0, qy: float = 0.0, qz: float = 0.0) -> dict:
    return {"position": [x, y, z], "orientation": [qw, qx, qy, qz]}


def _default_tool_poses() -> Dict[str, dict]:
    """Return a dict mapping tool_id -> pose for all 10 reference tools."""
    ids = sorted(REFERENCE_TOOLS.keys())
    poses = {}
    x0, y0, dx, dy = 0.38, 0.25, 0.06, 0.08
    for i, tid in enumerate(ids):
        col = i % 5
        row = i // 5
        poses[tid] = _make_pose(x0 + col * dx, y0 - row * dy, 0.0)
    return poses


def _default_workpiece_poses() -> Dict[str, dict]:
    """Return a dict mapping workpiece_id -> pose for all 10 workpieces."""
    ids = sorted(REFERENCE_WORKPIECES.keys())
    poses = {}
    x0, y0, dx, dy = 0.38, -0.15, 0.06, 0.08
    for i, tid in enumerate(ids):
        col = i % 5
        row = i // 5
        poses[tid] = _make_pose(x0 + col * dx, y0 - row * dy, 0.0)
    return poses


def _make_default_tools() -> Dict[str, "Tool"]:
    poses = _default_tool_poses()
    tools = {}
    for tid, info in REFERENCE_TOOLS.items():
        tools[tid] = Tool(
            tool_id=tid,
            name=info["name"],
            pose=poses[tid],
            mass_kg=info["mass_kg"],
            category=info["category"],
            grasp_width_m=info["grasp_width_m"],
        )
    return tools


def _make_default_workpieces() -> Dict[str, "Workpiece"]:
    poses = _default_workpiece_poses()
    wps = {}
    for wid, info in REFERENCE_WORKPIECES.items():
        wps[wid] = Workpiece(
            workpiece_id=wid,
            name=info["name"],
            pose=poses[wid],
            mass_kg=info["mass_kg"],
            grasp_width_m=info["grasp_width_m"],
        )
    return wps


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class RobotArm(BaseModel):
    """7-DOF Franka Emika Panda arm with parallel gripper."""

    joint_positions: List[float] = Field(
        default=HOME_POSE[:],
        description="Current joint angles in radians, length 7."
    )
    joint_velocities: List[float] = Field(
        default=[0.0] * 7,
        description="Joint velocities in rad/s, length 7."
    )
    joint_torques: List[float] = Field(
        default=[0.0] * 7,
        description="Measured joint torques in Nm, length 7."
    )
    end_effector_pose: dict = Field(
        default_factory=lambda: {
            "position": HOME_EE_POSITION[:],
            "orientation": HOME_EE_ORIENTATION[:],
        },
        description="6-DOF Cartesian pose of the end-effector in robot base frame."
    )
    gripper_width: float = Field(
        default=MAX_GRIPPER_WIDTH,
        ge=0.0,
        le=MAX_GRIPPER_WIDTH,
        description="Distance between gripper fingers in metres."
    )
    gripper_state: str = Field(
        default="opened",
        pattern=r"^(opened|closed|moving|grasping)$",
        description="Gripper state: 'opened', 'closed', 'moving', or 'grasping'."
    )
    is_grasped: bool = Field(
        default=False,
        description="True when gripper holds an object."
    )
    grasped_object_id: Optional[str] = Field(
        default=None,
        description="ID of the currently grasped Tool or Workpiece, or null."
    )
    external_force: dict = Field(
        default_factory=lambda: {"fx": 0.0, "fy": 0.0, "fz": 0.0,
                                  "mx": 0.0, "my": 0.0, "mz": 0.0},
        description="Estimated external wrench at end-effector."
    )
    collision_status: str = Field(
        default="none",
        pattern=r"^(none|contact|reflex_triggered)$",
        description="Collision state: 'none', 'contact', or 'reflex_triggered'."
    )
    arm_state: str = Field(
        default="IDLE",
        pattern=r"^(IDLE|MOVING|GRASPING|HOLDING|RELEASING|REFLEX_STOPPED)$",
        description="Arm state machine state."
    )


class Tool(BaseModel):
    """A graspable tool object on the table."""

    tool_id: str = Field(..., description="Unique identifier, e.g. 'wrench_01'.")
    name: str = Field(..., description="Display name from REFERENCE_TOOLS.")
    pose: dict = Field(..., description="Current pose in world frame (position + orientation).")
    mass_kg: float = Field(..., ge=0.01, le=2.0, description="Mass in kg.")
    grasped_by: Optional[str] = Field(default=None, description="RobotArm ID that currently grasps this tool, or null.")
    in_contact_with: List[str] = Field(default_factory=list, description="IDs of workpieces/objects this tool is contacting.")
    category: str = Field(..., pattern=r"^(turning|striking|gripping|prying)$",
                          description="Functional category.")
    grasp_width_m: float = Field(default=0.01, ge=0.001, le=0.08,
                                 description="Approximate width at grasping point in metres.")


class Workpiece(BaseModel):
    """An object to be manipulated (assembled, inserted, fastened)."""

    workpiece_id: str = Field(..., description="Unique identifier, e.g. 'peg_01'.")
    name: str = Field(..., description="Display name from REFERENCE_WORKPIECES.")
    pose: dict = Field(..., description="Current pose in world frame (position + orientation).")
    mass_kg: float = Field(..., ge=0.001, le=1.0, description="Mass in kg.")
    grasped_by: Optional[str] = Field(default=None, description="RobotArm ID if grasped.")
    inserted_into: Optional[str] = Field(default=None, description="ID of workpiece this is inserted into.")
    fastened: bool = Field(default=False, description="True if screw/bolt is fully tightened.")
    grasp_width_m: float = Field(default=0.01, ge=0.001, le=0.08,
                                 description="Approximate width at grasping point in metres.")


class Workspace(BaseModel):
    """Simulation state container."""

    table_surface_z: float = Field(default=0.0, description="Z-height of the table surface.")
    gravity: List[float] = Field(default=[0.0, 0.0, -9.81], description="Gravity vector m/s².")
    time_step: float = Field(default=0.002, gt=0.0, description="Physics timestep in seconds (500 Hz).")
    control_freq: float = Field(default=20.0, gt=0.0, description="Control frequency in Hz.")
    step_count: int = Field(default=0, ge=0, description="Current simulation step count.")
    horizon: int = Field(default=500, ge=1, le=1000, description="Max steps per episode.")
    current_task: str = Field(default="pick_and_place", description="Active task name.")
    task_progress: float = Field(default=0.0, ge=0.0, le=1.0,
                                 description="Normalized progress 0.0–1.0.")
    task_completed: bool = Field(default=False, description="True if task success criteria are met.")


class TaskSpec(BaseModel):
    """Describes the current task goal."""

    task_name: str = Field(default="pick_and_place", description="Name of the built-in task.")
    target_object_ids: List[str] = Field(default_factory=list, description="IDs of task-relevant objects.")
    goal_poses: dict = Field(default_factory=dict, description="Target poses for objects.")
    success_conditions: dict = Field(default_factory=dict, description="Conditions dict for success.")


class MechArmScenario(BaseModel):
    """Top-level scenario model holding the complete simulation state."""

    robot_arm: RobotArm = Field(default_factory=RobotArm, description="The robot arm.")
    tools: Dict[str, Tool] = Field(default_factory=_make_default_tools, description="Tools on the table, keyed by tool_id.")
    workpieces: Dict[str, Workpiece] = Field(default_factory=_make_default_workpieces,
                                              description="Workpieces on the table, keyed by workpiece_id.")
    workspace: Workspace = Field(default_factory=Workspace, description="Workspace/ simulation state.")
    task_spec: TaskSpec = Field(default_factory=TaskSpec, description="Current task specification.")


DATABASE_SCHEMA = [RobotArm, Tool, Workpiece, Workspace, TaskSpec, MechArmScenario]


# ---------------------------------------------------------------------------
# Helper utilities (deterministic, no randomness)
# ---------------------------------------------------------------------------

def _vec3_sub(a: List[float], b: List[float]) -> List[float]:
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def _vec3_norm(v: List[float]) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _vec3_dist(a: List[float], b: List[float]) -> float:
    return _vec3_norm(_vec3_sub(a, b))


def _quaternion_norm(q: List[float]) -> float:
    return math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])


def _quaternion_is_unit(q: List[float], tol: float = 1e-6) -> bool:
    return abs(_quaternion_norm(q) - 1.0) < tol


def _position_from_pose(pose: dict) -> List[float]:
    return pose["position"]


def _orientation_from_pose(pose: dict) -> List[float]:
    return pose["orientation"]


def _quaternion_multiply(a: List[float], b: List[float]) -> List[float]:
    """Hamilton product of quaternions (w, x, y, z)."""
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return [
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    ]


def _quaternion_conjugate(q: List[float]) -> List[float]:
    return [q[0], -q[1], -q[2], -q[3]]


def _quaternion_rotate_point(q: List[float], p: List[float]) -> List[float]:
    """Rotate point p by quaternion q (w, x, y, z)."""
    p_q = [0.0, p[0], p[1], p[2]]
    q_conj = _quaternion_conjugate(q)
    rotated = _quaternion_multiply(_quaternion_multiply(q, p_q), q_conj)
    return rotated[1:]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class MechArm:
    """A physics-based robotic simulation environment for tool-use manipulation.

    Controls a 7-DOF Franka Emika Panda robot arm with a parallel gripper
    operating on a tabletop workspace with graspable tools and workpieces.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MechArmScenario(**config)
        # Fill in task_spec defaults based on current_task if not provided
        self._sync_task_spec_from_workspace()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _sync_task_spec_from_workspace(self) -> None:
        """Ensure task_spec matches workspace.current_task."""
        task_name = self.config.workspace.current_task
        self.config.task_spec.task_name = task_name
        task_def = BUILT_IN_TASKS.get(task_name, BUILT_IN_TASKS["pick_and_place"])
        self.config.task_spec.target_object_ids = list(task_def["target_object_ids"])
        self.config.task_spec.goal_poses = dict(task_def["goal_poses"])
        self.config.task_spec.success_conditions = dict(task_def["success_conditions"])

    def _get_object_pose(self, obj_id: str) -> Optional[dict]:
        """Return the current pose of a tool or workpiece by ID, or None."""
        if obj_id in self.config.tools:
            return self.config.tools[obj_id].pose
        if obj_id in self.config.workpieces:
            return self.config.workpieces[obj_id].pose
        return None

    def _set_object_pose(self, obj_id: str, pose: dict) -> None:
        """Update the pose of a tool or workpiece by ID."""
        if obj_id in self.config.tools:
            self.config.tools[obj_id].pose = pose
        elif obj_id in self.config.workpieces:
            self.config.workpieces[obj_id].pose = pose

    def _get_grasp_width(self, obj_id: str) -> Optional[float]:
        """Return the grasp_width_m of an object, or None if unknown."""
        if obj_id in self.config.tools:
            return self.config.tools[obj_id].grasp_width_m
        if obj_id in self.config.workpieces:
            return self.config.workpieces[obj_id].grasp_width_m
        return None

    def _find_object_at_gripper(self) -> Optional[str]:
        """Find the ID of the closest object near the gripper (within 5 cm), or None."""
        ee_pos = _position_from_pose(self.config.robot_arm.end_effector_pose)
        best_id = None
        best_dist = 0.08  # threshold
        for tid, tool in self.config.tools.items():
            if tool.grasped_by is not None:
                continue
            d = _vec3_dist(ee_pos, _position_from_pose(tool.pose))
            if d < best_dist:
                best_dist = d
                best_id = tid
        for wid, wp in self.config.workpieces.items():
            if wp.grasped_by is not None:
                continue
            d = _vec3_dist(ee_pos, _position_from_pose(wp.pose))
            if d < best_dist:
                best_dist = d
                best_id = wid
        return best_id

    def _check_reachability(self, position: List[float]) -> bool:
        """Check if position is within the 855 mm spherical reach from base."""
        return _vec3_norm(position) <= MAX_REACH_M + 1e-9

    def _check_self_collision(self, joint_angles: List[float]) -> bool:
        """Simplified deterministic self-collision check for Panda arm."""
        j1, j2, j3, j4, j5, j6, j7 = joint_angles
        # Upper arm (j1-j2 segment) vs forearm (j4-j6 segment) collision
        if j2 < -1.2 and j4 > -0.8:
            return True
        # Upper arm vs hand (extreme folding)
        if j2 < -1.4 and j6 > 3.0:
            return True
        # Forearm vs hand (extreme wrist angles)
        if abs(j5) > 2.5 and abs(j7) > 2.5:
            return True
        return False

    def _check_path_collision(self, start_pose: dict, target_pose: dict) -> bool:
        """Check if the straight-line path between poses collides with any object.

        Returns True if a collision is detected (reflex would trigger).
        Simplified: sample mid-point and check proximity to objects.
        """
        start_pos = _position_from_pose(start_pose)
        target_pos = _position_from_pose(target_pose)
        # Sample 5 points along the path
        gripper_radius = 0.04
        for t in [0.0, 0.25, 0.5, 0.75, 1.0]:
            px = start_pos[0] + t * (target_pos[0] - start_pos[0])
            py = start_pos[1] + t * (target_pos[1] - start_pos[1])
            pz = start_pos[2] + t * (target_pos[2] - start_pos[2])
            point = [px, py, pz]
            # Check distance to each ungrasped object
            for tool in self.config.tools.values():
                if tool.grasped_by is not None:
                    continue
                obj_pos = _position_from_pose(tool.pose)
                d = _vec3_dist(point, obj_pos)
                obj_radius = tool.grasp_width_m * 0.5 + 0.01
                if d < gripper_radius + obj_radius:
                    return True
            for wp in self.config.workpieces.values():
                if wp.grasped_by is not None:
                    continue
                obj_pos = _position_from_pose(wp.pose)
                d = _vec3_dist(point, obj_pos)
                obj_radius = wp.grasp_width_m * 0.5 + 0.01
                if d < gripper_radius + obj_radius:
                    return True
        return False

    def _check_reflex_threshold(self) -> bool:
        """Deterministic check if external torques exceed reflex thresholds.

        Returns True if a reflex should trigger.
        Uses the external_force estimate and joint torques to decide.
        """
        arm = self.config.robot_arm
        if arm.collision_status == "reflex_triggered":
            return True
        # Simplified: check if any joint torque exceeds a threshold
        thresholds = [20.0, 20.0, 20.0, 20.0, 10.0, 10.0, 10.0]
        for i, tau in enumerate(arm.joint_torques):
            if abs(tau) > thresholds[i]:
                return True
        return False

    def _trigger_reflex(self) -> None:
        """Set collision_status to reflex_triggered and arm_state to REFLEX_STOPPED."""
        self.config.robot_arm.collision_status = "reflex_triggered"
        self.config.robot_arm.arm_state = "REFLEX_STOPPED"

    def _check_reflex_blocked(self) -> Optional[dict]:
        """If arm is in REFLEX_STOPPED, return an error dict; else None."""
        if self.config.robot_arm.collision_status == "reflex_triggered":
            return {"error": "ReflexTriggered",
                    "message": "Arm is in reflex-stopped state. Call reset to recover."}
        return None

    def _update_contacts(self) -> None:
        """Update in_contact_with lists for all tools based on proximity."""
        for tool in self.config.tools.values():
            tool.in_contact_with = []
            tool_pos = _position_from_pose(tool.pose)
            for wp in self.config.workpieces.values():
                wp_pos = _position_from_pose(wp.pose)
                if _vec3_dist(tool_pos, wp_pos) < 0.04:
                    tool.in_contact_with.append(wp.workpiece_id)
            # Also check other tools
            for other in self.config.tools.values():
                if other.tool_id == tool.tool_id:
                    continue
                other_pos = _position_from_pose(other.pose)
                if _vec3_dist(tool_pos, other_pos) < 0.04:
                    tool.in_contact_with.append(other.tool_id)

    def _update_grasped_object_pose(self) -> None:
        """If an object is grasped, update its pose to follow the end-effector."""
        arm = self.config.robot_arm
        if not arm.is_grasped or arm.grasped_object_id is None:
            return
        obj_pose = self._get_object_pose(arm.grasped_object_id)
        if obj_pose is None:
            return
        ee_pose = arm.end_effector_pose
        # Compute grasp offset: the vector from EE to object at grasp time
        # For simplicity, set the object pose to match the EE pose with a small
        # offset along the gripper z-axis (between the fingers)
        ee_pos = _position_from_pose(ee_pose)
        ee_orient = _orientation_from_pose(ee_pose)
        # Offset ~3 cm below the gripper (along negative z of end-effector)
        offset = _quaternion_rotate_point(ee_orient, [0.0, 0.0, -0.03])
        new_pos = [ee_pos[0] + offset[0], ee_pos[1] + offset[1], ee_pos[2] + offset[2]]
        new_pose = {"position": new_pos, "orientation": ee_orient[:]}
        self._set_object_pose(arm.grasped_object_id, new_pose)

    def _simulate_gravity_on_released(self, obj_id: str) -> None:
        """After release, make the object fall to the table surface (z=0)."""
        obj_pose = self._get_object_pose(obj_id)
        if obj_pose is None:
            return
        pos = list(_position_from_pose(obj_pose))
        # Fall to table: set z to half the object's height above table
        # Simplified: objects rest on table, so z = grasp_width_m/2 roughly
        if obj_id in self.config.tools:
            half_h = self.config.tools[obj_id].grasp_width_m * 0.5
        elif obj_id in self.config.workpieces:
            half_h = self.config.workpieces[obj_id].grasp_width_m * 0.5
        else:
            half_h = 0.005
        pos[2] = max(pos[2], half_h)  # Don't go below table
        # If above table, drop to table
        if pos[2] > 0.05:
            pos[2] = half_h
        obj_pose["position"] = pos

    def _increment_step(self) -> None:
        """Increment step_count by 1 (G20)."""
        self.config.workspace.step_count += 1

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def get_workspace_state(self) -> dict:
        """Return a full snapshot of the workspace.

        No side effects. Never fails.

        Returns:
            Dictionary containing robot arm joint positions, end-effector pose,
            gripper width and state, grasped object ID, all tool and workpiece
            poses, collision_status, step_count, task name, task_progress,
            and task_completed.
        """
        arm = self.config.robot_arm
        tools_snapshot = {}
        for tid, tool in self.config.tools.items():
            tools_snapshot[tid] = {
                "tool_id": tool.tool_id,
                "name": tool.name,
                "pose": tool.pose,
                "mass_kg": tool.mass_kg,
                "grasped_by": tool.grasped_by,
                "in_contact_with": list(tool.in_contact_with),
                "category": tool.category,
            }
        workpieces_snapshot = {}
        for wid, wp in self.config.workpieces.items():
            workpieces_snapshot[wid] = {
                "workpiece_id": wp.workpiece_id,
                "name": wp.name,
                "pose": wp.pose,
                "mass_kg": wp.mass_kg,
                "grasped_by": wp.grasped_by,
                "inserted_into": wp.inserted_into,
                "fastened": wp.fastened,
            }
        return {
            "joint_positions": list(arm.joint_positions),
            "joint_velocities": list(arm.joint_velocities),
            "end_effector_pose": dict(arm.end_effector_pose),
            "gripper_width": arm.gripper_width,
            "gripper_state": arm.gripper_state,
            "is_grasped": arm.is_grasped,
            "grasped_object_id": arm.grasped_object_id,
            "collision_status": arm.collision_status,
            "arm_state": arm.arm_state,
            "tools": tools_snapshot,
            "workpieces": workpieces_snapshot,
            "step_count": self.config.workspace.step_count,
            "current_task": self.config.workspace.current_task,
            "task_progress": self.config.workspace.task_progress,
            "task_completed": self.config.workspace.task_completed,
        }

    @tool
    def move_to_pose(self, position: List[float], orientation: List[float],
                     speed: float = 0.5) -> dict:
        """Move the end-effector to a target Cartesian pose.

        Uses Cartesian impedance control. Motion respects joint limits,
        velocity limits, and self-collision avoidance.

        Args:
            position: Target (x, y, z) in metres relative to robot base.
            orientation: Target orientation as (w, x, y, z) quaternion.
            speed: Fraction of max Cartesian velocity (max 2 m/s).

        Returns:
            Dictionary with success (bool), final_pose (dict),
            collision_event (bool), distance_error_m (float).

        Raises:
            PoseUnreachable: target position outside 855 mm spherical reach.
            InvalidQuaternion: orientation quaternion not unit-norm.
            ReflexTriggered: arm is in reflex-stopped state or collision during motion.
        """
        # G6: Check reflex blocked
        blocked = self._check_reflex_blocked()
        if blocked:
            return blocked

        # G2: Check quaternion norm
        if not _quaternion_is_unit(orientation):
            return {"error": "InvalidQuaternion",
                    "message": "Orientation quaternion is not unit-norm."}

        # G1: Check reachability
        if not self._check_reachability(position):
            return {"error": "PoseUnreachable",
                    "message": f"Target position {position} is outside the 855 mm spherical reachable workspace."}

        # G19: Check if already moving
        if self.config.robot_arm.arm_state == "MOVING":
            return {"error": "AlreadyMoving",
                    "message": "Arm is already executing a motion command."}

        # Begin motion
        arm = self.config.robot_arm
        arm.arm_state = "MOVING"
        start_pose = dict(arm.end_effector_pose)

        # Check for collision along path (G5)
        collision_detected = self._check_path_collision(start_pose,
                                                        {"position": position, "orientation": orientation})

        if collision_detected:
            # Trigger reflex (G5)
            self._trigger_reflex()
            # Update contacts
            self._update_contacts()
            self._increment_step()
            return {
                "error": "ReflexTriggered",
                "message": "Collision detected during motion. Reflex stop triggered.",
                "final_pose": dict(arm.end_effector_pose),
                "collision_event": True,
                "distance_error_m": _vec3_dist(
                    _position_from_pose(arm.end_effector_pose), position),
            }

        # Simulate external torques during motion; check reflex threshold (G5)
        simulated_torques = [
            2.0 + abs(position[0]) * 3.0,
            1.5 + abs(position[1]) * 2.0,
            1.0,
            2.5 + abs(position[2]) * 4.0,
            0.5,
            0.3,
            0.2,
        ]
        arm.joint_torques = simulated_torques
        if self._check_reflex_threshold():
            self._trigger_reflex()
            self._update_contacts()
            self._increment_step()
            return {
                "error": "ReflexTriggered",
                "message": "External torque exceeded reflex threshold during motion.",
                "final_pose": dict(arm.end_effector_pose),
                "collision_event": True,
                "distance_error_m": _vec3_dist(
                    _position_from_pose(arm.end_effector_pose), position),
            }

        # Successful motion: update EE pose
        arm.end_effector_pose = {
            "position": list(position),
            "orientation": list(orientation),
        }

        # Update grasped object pose (G21)
        self._update_grasped_object_pose()

        # Update contacts
        self._update_contacts()

        # Finalize joint torques and velocities after motion
        arm.joint_velocities = [0.0] * 7

        # Update joint positions (simplified inverse kinematics placeholder)
        # In a full simulation, this would compute actual joint angles from the EE pose.
        # For our simplified model, we approximate the motion.
        arm.joint_positions = [
            position[1] * 0.5,                # j1 roughly related to y
            -0.785 + position[0] * 0.3,       # j2 roughly related to x
            0.0,
            -2.356 + position[2] * 0.5,       # j4 roughly related to z
            0.0,
            1.571,
            0.785,
        ]

        arm.arm_state = "IDLE"
        self._increment_step()

        return {
            "success": True,
            "final_pose": dict(arm.end_effector_pose),
            "collision_event": False,
            "distance_error_m": 0.0,
        }

    @tool
    def move_to_joint_position(self, joint_angles: List[float], speed: float = 0.5) -> dict:
        """Move the arm to a target set of joint angles.

        Uses joint impedance control. Motion respects velocity/acceleration
        limits and self-collision avoidance.

        Args:
            joint_angles: Target joint angles in radians, len=7.
            speed: Fraction of max joint velocity.

        Returns:
            Dictionary with success (bool), final_joint_positions (list),
            collision_event (bool).

        Raises:
            JointLimitViolation: any target angle outside joint limits.
            SelfCollisionViolation: target configuration triggers self-collision.
            ReflexTriggered: collision reflex during motion.
        """
        # G6: Check reflex blocked
        blocked = self._check_reflex_blocked()
        if blocked:
            return blocked

        # Validate length
        if len(joint_angles) != 7:
            return {"error": "InvalidInput",
                    "message": "joint_angles must have exactly 7 elements."}

        # G3: Check joint limits
        for i in range(7):
            lower, upper, _, _ = JOINT_LIMITS[i]
            if joint_angles[i] < lower or joint_angles[i] > upper:
                return {
                    "error": "JointLimitViolation",
                    "message": f"Joint {i+1} angle {joint_angles[i]:.4f} rad is outside "
                               f"limits [{lower:.4f}, {upper:.4f}].",
                }

        # G4: Check self-collision
        if self._check_self_collision(joint_angles):
            return {
                "error": "SelfCollisionViolation",
                "message": f"Target joint configuration {joint_angles} would trigger self-collision.",
            }

        # G19: Check if already moving
        if self.config.robot_arm.arm_state == "MOVING":
            return {"error": "AlreadyMoving",
                    "message": "Arm is already executing a motion command."}

        arm = self.config.robot_arm
        arm.arm_state = "MOVING"

        # Check for reflex during motion (G5) - simplified: simulate random-like check
        # Deterministic: check if any joint would move through a "danger zone"
        reflex_during = False
        for i in range(7):
            delta = abs(joint_angles[i] - arm.joint_positions[i])
            if delta > 2.5:  # Large sudden motion could trigger reflex
                reflex_during = True
                break

        if reflex_during:
            self._trigger_reflex()
            self._increment_step()
            return {
                "error": "ReflexTriggered",
                "message": "Large joint motion detected. Reflex stop triggered.",
                "final_joint_positions": list(arm.joint_positions),
                "collision_event": True,
            }

        # Update joint positions
        old_positions = list(arm.joint_positions)
        arm.joint_positions = list(joint_angles)

        # Compute updated EE pose (simplified - approximate from joint angles)
        new_ee_pos = [
            0.3 + joint_angles[1] * 0.2 + 0.1,   # rough approximation
            joint_angles[0] * 0.1,
            0.5 + joint_angles[3] * 0.1,
        ]
        arm.end_effector_pose = {
            "position": new_ee_pos,
            "orientation": [1.0, 0.0, 0.0, 0.0],
        }

        # Update grasped object pose (G21)
        self._update_grasped_object_pose()

        # Update contacts
        self._update_contacts()

        # Simulate joint torques/velocities
        velocities = []
        torques = []
        for i in range(7):
            v = (joint_angles[i] - old_positions[i]) * 20.0  # crude velocity estimate
            velocities.append(v)
            torques.append(abs(v) * 5.0)
        arm.joint_velocities = velocities
        arm.joint_torques = torques

        arm.arm_state = "IDLE"
        self._increment_step()

        return {
            "success": True,
            "final_joint_positions": list(arm.joint_positions),
            "collision_event": False,
        }

    @tool
    def gripper_home(self) -> dict:
        """Calibrate the gripper to find the maximum grasp width.

        Moves gripper fingers to fully open position. Sets gripper_width
        to 0.08 m and gripper_state to 'opened'.

        Returns:
            Dictionary with success (bool), max_width_m (float).

        Raises:
            GripperError: if gripper fails to home (e.g., obstruction).
            ReflexTriggered: if arm is in reflex-stopped state.
        """
        blocked = self._check_reflex_blocked()
        if blocked:
            return blocked

        arm = self.config.robot_arm
        # G12: Set width to max and state to opened
        arm.gripper_width = MAX_GRIPPER_WIDTH
        arm.gripper_state = "opened"
        self._increment_step()

        return {"success": True, "max_width_m": MAX_GRIPPER_WIDTH}

    @tool
    def gripper_move(self, width: float, speed: float = 0.05) -> dict:
        """Open or close the gripper to a specified width.

        Args:
            width: Target finger distance in metres, range 0.0–0.08.
            speed: Movement speed in m/s per finger (max 0.05 m/s).

        Returns:
            Dictionary with success (bool), final_width_m (float).

        Raises:
            WidthOutOfRange: target width outside [0, max_width].
            GripperError: gripper communication failure.
            ReflexTriggered: if arm is in reflex-stopped state.
        """
        blocked = self._check_reflex_blocked()
        if blocked:
            return blocked

        # Validate width
        if width < 0.0 or width > MAX_GRIPPER_WIDTH:
            return {"error": "WidthOutOfRange",
                    "message": f"Target width {width:.4f} m is outside [0, {MAX_GRIPPER_WIDTH}]."}

        arm = self.config.robot_arm

        # G13: Transition through 'moving' then to final state
        arm.gripper_state = "moving"
        arm.gripper_width = width

        # Determine final state (G13)
        if width <= MAX_GRIPPER_WIDTH / 2:
            arm.gripper_state = "closed"
        else:
            arm.gripper_state = "opened"

        self._increment_step()

        return {"success": True, "final_width_m": width}

    @tool
    def gripper_grasp(self, width: float, speed: float = 0.03, force: float = 20.0,
                      epsilon_inner: float = 0.005, epsilon_outer: float = 0.005) -> dict:
        """Attempt to grasp an object.

        Closes the gripper with specified force. If an object is between
        the fingers and its width falls within the epsilon window, the
        grasp succeeds.

        Args:
            width: Expected object width in metres.
            speed: Closing speed in m/s per finger.
            force: Grasping force in N (max 70 continuous, 140 peak).
            epsilon_inner: Inner tolerance in metres.
            epsilon_outer: Outer tolerance in metres.

        Returns:
            Dictionary with success (bool), final_width_m (float),
            grasped_object_id (str or null).

        Raises:
            WidthOutOfRange: target width outside [0, max_width].
            ForceOutOfRange: force outside [0, 140].
            ReflexTriggered: arm in reflex-stopped state.
        """
        blocked = self._check_reflex_blocked()
        if blocked:
            return blocked

        # G8: Check width range
        if width < 0.0 or width > MAX_GRIPPER_WIDTH:
            return {"error": "WidthOutOfRange",
                    "message": f"Width {width:.4f} m is outside [0, {MAX_GRIPPER_WIDTH}]."}

        # G9: Check force range
        if force < 0.0 or force > GRIPPER_FORCE_MAX:
            return {"error": "ForceOutOfRange",
                    "message": f"Force {force:.1f} N is outside [0, {GRIPPER_FORCE_MAX}]."}

        arm = self.config.robot_arm

        # G22: Can only grasp one object at a time
        if arm.is_grasped:
            return {
                "success": False,
                "final_width_m": arm.gripper_width,
                "grasped_object_id": arm.grasped_object_id,
                "message": "Already grasping an object. Release it first.",
            }

        arm.gripper_state = "grasping"

        # Find object near gripper
        obj_id = self._find_object_at_gripper()

        if obj_id is None:
            # G23: No object found, grasp fails
            arm.gripper_width = min(width, MAX_GRIPPER_WIDTH)
            if arm.gripper_width <= MAX_GRIPPER_WIDTH / 2:
                arm.gripper_state = "closed"
            else:
                arm.gripper_state = "opened"
            self._increment_step()
            return {
                "success": False,
                "final_width_m": arm.gripper_width,
                "grasped_object_id": None,
            }

        # G7: Check if object width falls within epsilon window
        obj_width = self._get_grasp_width(obj_id)
        if obj_width is None:
            obj_width = width  # fallback

        lower_bound = width - epsilon_inner
        upper_bound = width + epsilon_outer

        if lower_bound < obj_width < upper_bound:
            # Success! (G7)
            arm.is_grasped = True
            arm.grasped_object_id = obj_id
            arm.gripper_width = obj_width
            arm.gripper_state = "grasping"
            # Update the object's grasped_by field
            if obj_id in self.config.tools:
                self.config.tools[obj_id].grasped_by = "panda_arm"
            elif obj_id in self.config.workpieces:
                self.config.workpieces[obj_id].grasped_by = "panda_arm"
            # Update grasped object pose immediately
            self._update_grasped_object_pose()
            self._increment_step()
            return {
                "success": True,
                "final_width_m": arm.gripper_width,
                "grasped_object_id": obj_id,
            }
        else:
            # G23: Object width outside epsilon window
            arm.gripper_width = min(width, MAX_GRIPPER_WIDTH)
            if arm.gripper_width <= MAX_GRIPPER_WIDTH / 2:
                arm.gripper_state = "closed"
            else:
                arm.gripper_state = "opened"
            self._increment_step()
            return {
                "success": False,
                "final_width_m": arm.gripper_width,
                "grasped_object_id": None,
            }

    @tool
    def gripper_stop(self) -> dict:
        """Immediately halt gripper movement, hold current force.

        Sets gripper_state to 'closed' if current width <= max_width/2,
        else 'opened'.

        Returns:
            Dictionary with success (bool).

        Raises:
            GripperError: gripper communication failure.
            ReflexTriggered: if arm in reflex-stopped state.
        """
        blocked = self._check_reflex_blocked()
        if blocked:
            return blocked

        arm = self.config.robot_arm

        # G14: Set state based on current width
        if arm.gripper_width <= MAX_GRIPPER_WIDTH / 2:
            arm.gripper_state = "closed"
        else:
            arm.gripper_state = "opened"

        return {"success": True}

    @tool
    def release_object(self, speed: float = 0.05) -> dict:
        """Release a grasped object by opening the gripper.

        Args:
            speed: Gripper opening speed in m/s per finger.

        Returns:
            Dictionary with success (bool), object_released_id (str).

        Raises:
            NotGrasping: if is_grasped is False.
            ReflexTriggered: if arm in reflex-stopped state.
        """
        blocked = self._check_reflex_blocked()
        if blocked:
            return blocked

        arm = self.config.robot_arm

        # G10: Check if grasping
        if not arm.is_grasped or arm.grasped_object_id is None:
            return {"error": "NotGrasping",
                    "message": "No object is currently grasped."}

        released_id = arm.grasped_object_id

        # Clear grasp state
        arm.is_grasped = False
        arm.grasped_object_id = None

        # Clear the object's grasped_by field
        if released_id in self.config.tools:
            self.config.tools[released_id].grasped_by = None
        elif released_id in self.config.workpieces:
            self.config.workpieces[released_id].grasped_by = None

        # Open gripper (G11)
        arm.gripper_width = MAX_GRIPPER_WIDTH
        arm.gripper_state = "opened"

        # G11: Object becomes subject to gravity
        self._simulate_gravity_on_released(released_id)

        # Update contacts
        self._update_contacts()

        self._increment_step()

        return {"success": True, "object_released_id": released_id}

    @tool
    def check_task_status(self) -> dict:
        """Evaluate all success_conditions for the current task.

        Updates task_progress and task_completed based on scene state.

        Returns:
            Dictionary with task_name, task_completed (bool),
            task_progress (float), conditions_met (dict),
            conditions_unmet (dict). Never fails.
        """
        ws = self.config.workspace
        task_spec = self.config.task_spec

        # G18: If already completed, return completed state
        if ws.task_completed:
            return {
                "task_name": ws.current_task,
                "task_completed": True,
                "task_progress": 1.0,
                "conditions_met": dict(task_spec.success_conditions),
                "conditions_unmet": {},
            }

        conditions = task_spec.success_conditions
        conditions_met = {}
        conditions_unmet = {}
        total = len(conditions) if conditions else 1
        met_count = 0

        for cond_name, cond in conditions.items():
            cond_type = cond.get("type", "")
            result = self._evaluate_condition(cond_name, cond, cond_type)
            if result:
                conditions_met[cond_name] = True
                met_count += 1
            else:
                conditions_unmet[cond_name] = False

        # Update progress
        ws.task_progress = met_count / total if total > 0 else 0.0

        # G17: Check if all conditions met
        if met_count == total and total > 0:
            ws.task_completed = True
            ws.task_progress = 1.0

        return {
            "task_name": ws.current_task,
            "task_completed": ws.task_completed,
            "task_progress": ws.task_progress,
            "conditions_met": conditions_met,
            "conditions_unmet": conditions_unmet,
        }

    def _evaluate_condition(self, cond_name: str, cond: dict, cond_type: str) -> bool:
        """Evaluate a single success condition. Returns True if met."""
        if cond_type == "pose_match":
            return self._eval_pose_match(cond)
        elif cond_type == "peg_in_hole":
            return self._eval_peg_in_hole(cond)
        elif cond_type == "bolt_fastened":
            return self._eval_bolt_fastened(cond)
        elif cond_type == "stacked":
            return self._eval_stacked(cond)
        elif cond_type == "nail_flush":
            return self._eval_nail_flush(cond)
        return False

    def _eval_pose_match(self, cond: dict) -> bool:
        """Check if an object is at its target pose within tolerances."""
        obj_id = cond.get("object_id", "")
        obj_pose = self._get_object_pose(obj_id)
        if obj_pose is None:
            return False
        # Get target from goal_poses
        target = self.config.task_spec.goal_poses.get(obj_id)
        if target is None:
            return False
        pos_tol = cond.get("position_tolerance", 0.02)
        orient_tol_deg = cond.get("orientation_tolerance_deg", 5.0)
        orient_tol_rad = math.radians(orient_tol_deg)

        obj_pos = _position_from_pose(obj_pose)
        tgt_pos = _position_from_pose(target)
        pos_dist = _vec3_dist(obj_pos, tgt_pos)
        if pos_dist > pos_tol:
            return False

        # Orientation check: dot product of quaternions near 1
        obj_orient = _orientation_from_pose(obj_pose)
        tgt_orient = _orientation_from_pose(target)
        dot = abs(obj_orient[0] * tgt_orient[0] + obj_orient[1] * tgt_orient[1]
                  + obj_orient[2] * tgt_orient[2] + obj_orient[3] * tgt_orient[3])
        # For unit quaternions, dot = cos(angle/2); angle < tol means dot > cos(tol/2)
        if dot < math.cos(orient_tol_rad / 2.0):
            return False

        # Also check object is not grasped (released)
        if obj_id in self.config.tools:
            if self.config.tools[obj_id].grasped_by is not None:
                return False
        if obj_id in self.config.workpieces:
            if self.config.workpieces[obj_id].grasped_by is not None:
                return False
        return True

    def _eval_peg_in_hole(self, cond: dict) -> bool:
        """Check if peg is inserted into hole."""
        peg_id = cond.get("peg_id", "")
        hole_id = cond.get("hole_id", "")
        peg = self.config.workpieces.get(peg_id)
        hole = self.config.workpieces.get(hole_id)
        if peg is None or hole is None:
            return False
        # Check if peg is inserted_into hole
        if peg.inserted_into == hole_id:
            return True
        # Also check via geometry: peg position near hole center and peg z low
        peg_pos = _position_from_pose(peg.pose)
        hole_pos = _position_from_pose(hole.pose)
        xy_dist = math.sqrt((peg_pos[0] - hole_pos[0]) ** 2 + (peg_pos[1] - hole_pos[1]) ** 2)
        if xy_dist < 0.015 and peg_pos[2] < hole_pos[2] + 0.01:
            peg.inserted_into = hole_id
            return True
        return False

    def _eval_bolt_fastened(self, cond: dict) -> bool:
        """Check if bolt is fastened using the required tool."""
        bolt_id = cond.get("bolt_id", "")
        tool_id = cond.get("tool_id", "")
        bolt = self.config.workpieces.get(bolt_id)
        if bolt is None:
            return False
        if bolt.fastened:
            return True
        # Check if bolt is near nut and appropriate tool is in contact
        nut_id = "nut_01"
        nut = self.config.workpieces.get(nut_id)
        tool = self.config.tools.get(tool_id)
        if tool is None or nut is None:
            return False
        bolt_pos = _position_from_pose(bolt.pose)
        nut_pos = _position_from_pose(nut.pose)
        tool_pos = _position_from_pose(tool.pose)
        # Bolt near nut and tool in contact with bolt
        if (_vec3_dist(bolt_pos, nut_pos) < 0.02 and
                _vec3_dist(tool_pos, bolt_pos) < 0.04):
            bolt.fastened = True
            return True
        return False

    def _eval_stacked(self, cond: dict) -> bool:
        """Check if top block is stably placed on bottom block."""
        top_id = cond.get("top_id", "")
        bottom_id = cond.get("bottom_id", "")
        top = self.config.workpieces.get(top_id)
        bottom = self.config.workpieces.get(bottom_id)
        if top is None or bottom is None:
            return False
        # Top must not be grasped
        if top.grasped_by is not None:
            return False
        top_pos = _position_from_pose(top.pose)
        bottom_pos = _position_from_pose(bottom.pose)
        # Horizontal offset < 1 cm
        horiz = math.sqrt((top_pos[0] - bottom_pos[0]) ** 2 + (top_pos[1] - bottom_pos[1]) ** 2)
        if horiz > 0.01:
            return False
        # Top bottom_z within 3 mm of block top_z (block height ~ 40 mm)
        top_bottom_z = top_pos[2] - top.grasp_width_m * 0.5
        bottom_top_z = bottom_pos[2] + bottom.grasp_width_m * 0.5
        if abs(top_bottom_z - bottom_top_z) > 0.003:
            return False
        return True

    def _eval_nail_flush(self, cond: dict) -> bool:
        """Check if nail tip is flush with the surface."""
        nail_id = cond.get("nail_id", "")
        surface_id = cond.get("surface_id", "")
        nail = self.config.workpieces.get(nail_id)
        surface = self.config.workpieces.get(surface_id)
        if nail is None or surface is None:
            return False
        nail_pos = _position_from_pose(nail.pose)
        surf_pos = _position_from_pose(surface.pose)
        # Nail tip z offset < 2 mm from surface top
        surface_top_z = surf_pos[2] + surface.grasp_width_m * 0.5
        # Nail tip is at nail position z + half its length (nail length ~ 50 mm)
        nail_length = 0.05
        nail_tip_z = nail_pos[2] + nail_length * 0.5
        if abs(nail_tip_z - surface_top_z) < 0.002:
            # Also check horizontal alignment
            horiz = math.sqrt((nail_pos[0] - surf_pos[0]) ** 2 + (nail_pos[1] - surf_pos[1]) ** 2)
            if horiz < 0.02:
                return True
        return False

    @tool
    def reset(self, seed: Optional[int] = None) -> dict:
        """Reset the environment to initial conditions for a new episode.

        Args:
            seed: Optional RNG seed for deterministic reset.
                  (Used for object placement randomization if provided.)

        Returns:
            Dictionary with initial workspace state.
        """
        # G15: Reset robot to home configuration
        arm = self.config.robot_arm
        arm.joint_positions = list(HOME_POSE)
        arm.joint_velocities = [0.0] * 7
        arm.joint_torques = [0.0] * 7
        arm.end_effector_pose = {
            "position": list(HOME_EE_POSITION),
            "orientation": list(HOME_EE_ORIENTATION),
        }
        arm.gripper_width = MAX_GRIPPER_WIDTH
        arm.gripper_state = "opened"
        arm.is_grasped = False
        arm.grasped_object_id = None
        arm.external_force = {"fx": 0.0, "fy": 0.0, "fz": 0.0,
                              "mx": 0.0, "my": 0.0, "mz": 0.0}
        arm.collision_status = "none"
        arm.arm_state = "IDLE"

        # Reset tools to initial poses
        tool_poses = _default_tool_poses()
        for tid, tool in self.config.tools.items():
            if tid in tool_poses:
                tool.pose = dict(tool_poses[tid])
            tool.grasped_by = None
            tool.in_contact_with = []

        # Reset workpieces to initial poses
        wp_poses = _default_workpiece_poses()
        for wid, wp in self.config.workpieces.items():
            if wid in wp_poses:
                wp.pose = dict(wp_poses[wid])
            wp.grasped_by = None
            wp.inserted_into = None
            wp.fastened = False

        # G16: Reset workspace counters
        ws = self.config.workspace
        ws.step_count = 0
        ws.task_progress = 0.0
        ws.task_completed = False

        # If seed is provided, use it for deterministic randomization
        if seed is not None:
            # Deterministic placement offset based on seed
            rng = __import__("random").Random(seed)
            for tid, tool in self.config.tools.items():
                if tid in tool_poses:
                    pos = list(tool_poses[tid]["position"])
                    pos[0] += rng.uniform(-0.01, 0.01)
                    pos[1] += rng.uniform(-0.01, 0.01)
                    tool.pose["position"] = pos
            for wid, wp in self.config.workpieces.items():
                if wid in wp_poses:
                    pos = list(wp_poses[wid]["position"])
                    pos[0] += rng.uniform(-0.01, 0.01)
                    pos[1] += rng.uniform(-0.01, 0.01)
                    wp.pose["position"] = pos

        # Sync task spec
        self._sync_task_spec_from_workspace()

        return self.get_workspace_state()


TOOL_CLASS = MechArm
