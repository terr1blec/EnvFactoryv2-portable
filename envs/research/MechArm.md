# MechArm — A Robotic Tool-Use Manipulation Simulation Environment

## 1. Direction

**MechArm** fills the gap of a physics-based robotic simulation environment for tool-use manipulation — a domain entirely absent from the existing catalogue. It models a 7-DOF Franka Emika Panda robot arm (with parallel gripper) operating on a tabletop workspace with graspable tools and objects, exposed through a high-level action API faithful to the real Franka Control Interface (FCI) and the robosuite/MuJoCo simulation paradigm.

## 2. Overview

MechArm simulates a 7-DOF collaborative robot arm (Franka Emika Panda) mounted on a fixed table. The arm has a two-finger parallel gripper (Franka Hand) and is surrounded by task-specific objects: tools (wrench, screwdriver, hammer, pliers) and workpieces (peg, bolt, nut, block). The agent controls the robot by commanding end-effector Cartesian poses, joint positions, or gripper actions; the simulator resolves physics (collision, contact, grasping, friction) via a MuJoCo physics engine. The core resources are the **RobotArm** (7 joints + gripper), **Tool** and **Workpiece** objects on the table, and a **Workspace** that tracks scene state. The environment exposes a small set of high-level manipulation steps (move to pose, grasp, release, move joint) from which the agent must sequence tool-use behaviours — pick-and-place, peg-in-hole insertion, screw turning, hammering — to complete a given task.

Sources:
- Franka Emika Panda datasheet (7 DOF, joint limits, 3 kg payload, 855 mm reach, torque sensing) [Franka Emika Panda Datasheet]
- libfranka FCI API (Robot, Gripper, control modes, RobotState) [Franka Control Interface Overview]
- Franka Gripper API (homing, move, grasp, readOnce) [franka_gripper documentation]
- robosuite v1.5 API (make/reset/step, OSC controllers, manipulation tasks) [robosuite Basic Usage]
- Panda URDF joint limits (radians from franka_ros) [franka_ros/joint_limits.yaml]

## 3. Entities

### 3.1 RobotArm

The 7-DOF arm with a parallel gripper. Modeled after Franka Emika Panda.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `joint_positions` | list[float] | len=7, each within joint_limits | `[0, -0.785, 0, -2.356, 0, 1.571, 0.785]` | Current joint angles in radians. Joint limits (rad): j1 ±2.8973, j2 ±1.7628, j3 ±2.8973, j4 [-3.0718, -0.0698], j5 ±2.8973, j6 [-0.0175, 3.7525], j7 ±2.8973. [Source: franka_ros joint_limits.yaml] |
| `joint_velocities` | list[float] | len=7 | `[0]*7` | Joint velocities in rad/s. Limits: j1–j4 2.175, j5–j7 2.610. |
| `joint_torques` | list[float] | len=7 | `[0]*7` | Measured joint torques in Nm. [Source: FCI RobotState] |
| `end_effector_pose` | dict | position (x,y,z) in m, orientation (w,x,y,z) quaternion | Home pose | Current 6-DOF Cartesian pose of the end-effector frame (EE) in the robot base frame. The transformation O_T_EE from base to end-effector. [Source: FCI RobotState] |
| `gripper_width` | float | 0.0–0.08 m | 0.08 | Distance between the two gripper fingers in meters. [Source: Franka Hand, max travel 80 mm] |
| `gripper_state` | str | 'opened', 'closed', 'moving', 'grasping' | 'opened' | Current gripper state. |
| `is_grasped` | bool | — | False | True when gripper holds an object (both fingerpads in contact with same object). [Source: robosuite _check_grasp] |
| `grasped_object_id` | str | nullable | null | ID of the currently grasped Tool or Workpiece, if any. |
| `external_force` | dict | (fx, fy, fz) in N, (mx, my, mz) in Nm | zero | Estimated external wrench at the end-effector. [Source: FCI RobotState O_F_ext_hat_K] |
| `collision_status` | str | 'none', 'contact', 'reflex_triggered' | 'none' | Whether the arm is in contact or has triggered a reflex safety stop. |

### 3.2 Tool

A graspable tool object on the table.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `tool_id` | str | unique | — | Identifier, e.g., 'wrench_01', 'screwdriver_01'. |
| `name` | str | one of REFERENCE_TOOLS | — | Display name, e.g., 'Wrench', 'Screwdriver', 'Hammer', 'Pliers'. |
| `pose` | dict | position (x,y,z), orientation (w,x,y,z) | — | Current pose in world frame. |
| `mass_kg` | float | 0.05–2.0 | per tool | Mass in kg. [Source: typical tool weights] |
| `grasped_by` | str | nullable | null | RobotArm ID that currently grasps this tool, or null. |
| `in_contact_with` | list[str] | — | [] | IDs of workpieces or other objects this tool is currently contacting. |
| `category` | str | 'turning', 'striking', 'gripping', 'prying' | — | Functional category determining which task interactions this tool supports. |

### 3.3 Workpiece

An object to be manipulated (assembled, inserted, fastened).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `workpiece_id` | str | unique | — | e.g., 'peg_01', 'bolt_01', 'nut_01', 'block_01'. |
| `name` | str | one of REFERENCE_WORKPIECES | — | e.g., 'Peg', 'Bolt', 'Nut', 'Block'. |
| `pose` | dict | position, orientation | — | Current pose in world frame. |
| `mass_kg` | float | 0.01–1.0 | per workpiece | Mass. |
| `grasped_by` | str | nullable | null | RobotArm ID if grasped. |
| `inserted_into` | str | nullable | null | ID of workpiece this is inserted into (e.g., peg in hole). |
| `fastened` | bool | — | False | True if screw/bolt is fully tightened. |

### 3.4 Workspace

The simulation state container.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `table_surface_z` | float | — | 0.0 | Z-height of the table surface in world frame. |
| `gravity` | list[float] | len=3 | `[0, 0, -9.81]` | Gravity vector m/s². |
| `time_step` | float | > 0 | 0.002 | Physics timestep in seconds (500 Hz). [Source: MuJoCo default] |
| `control_freq` | float | > 0 | 20 | Control frequency in Hz (actions per second). [Source: robosuite default] |
| `step_count` | int | 0–horizon | 0 | Current step in episode. |
| `horizon` | int | 1–1000 | 500 | Max steps per episode. [Source: robosuite default horizon] |
| `current_task` | str | one of BUILT_IN_TASKS | — | Active task, e.g., 'pick_and_place', 'peg_in_hole', 'tool_use_screw', 'stack_blocks'. |
| `task_progress` | float | 0.0–1.0 | 0.0 | Normalised progress toward task completion. |
| `task_completed` | bool | — | False | Set True when task success criteria are met. |

### 3.5 TaskSpec

Describes the current task goal.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `task_name` | str | — | — | One of the built-in tasks. |
| `target_object_ids` | list[str] | — | — | IDs of objects relevant to this task. |
| `goal_poses` | dict | — | — | Target poses for objects (e.g., where to place, where to insert). |
| `success_conditions` | dict | — | — | Conditions dict: e.g., `{"peg_in_hole": True, "bolt_fastened": True}`. |

## 4. Tools

### 4.1 get_workspace_state

Returns a full snapshot of the workspace: robot arm joint positions, end-effector pose, gripper width and state, grasped object ID, all tool and workpiece poses, collision_status, step_count, task name, task_progress, and task_completed. No side effects.

**Parameters**: None  
**Returns**: dict with all field values described above.  
**Errors**: Never.  
**Source**: Analogous to `franka::Robot::readOnce()` for robot state and robosuite environment observation.

### 4.2 move_to_pose

Moves the end-effector to a target Cartesian pose (position + orientation) in the robot base frame. Uses the robot's internal Cartesian impedance controller (motion generator style — like FCI `robot.control(motion_generator_callback)` with `ControllerMode::kCartesianImpedance`). The trajectory is resolved at the physics layer; motion is smooth and respects joint limits, velocity limits, and self-collision avoidance.

**Parameters**:
| Param | Type | Default | Description |
|---|---|---|---|
| `position` | list[float] | required | Target (x, y, z) in metres relative to robot base. Must be within reachable workspace (855 mm spherical radius from base). [Source: Panda datasheet] |
| `orientation` | list[float] | required | Target orientation as (w, x, y, z) quaternion. |
| `speed` | float | 0.5 | Fraction of max Cartesian velocity (max 2 m/s). [Source: Panda datasheet] |

**Behavior**: The arm moves the end-effector from its current pose toward the target via smooth interpolation, respecting velocity and acceleration limits. The internal impedance controller tracks the motion. If the target is unreachable (outside workspace or would violate joint limits), the move stops with a warning and returns partial progress. If a collision is detected during motion (estimated external torque exceeds configured thresholds), a reflex stop triggers and `collision_status` becomes 'reflex_triggered'. [Source: FCI — internal Cartesian impedance controller, reflex thresholds]

**Returns**: dict with `success` (bool), `final_pose` (dict), `collision_event` (bool), `distance_error_m` (float).

**Errors**:
- `PoseUnreachable` — target position outside 855 mm spherical reach or causes joint limit violation.
- `ReflexTriggered` — motion stopped by collision reflex.
- `InvalidQuaternion` — orientation quaternion is not unit-norm.

### 4.3 move_to_joint_position

Moves the arm to a target set of joint angles. Uses the internal joint impedance controller (like FCI `robot.control()` returning `JointPositions`). [Source: FCI — joint position motion generator]

**Parameters**:
| Param | Type | Default | Description |
|---|---|---|---|
| `joint_angles` | list[float] | required | Target joint angles in radians, len=7. Each must be within joint_limits. |
| `speed` | float | 0.5 | Fraction of max joint velocity (2.175 rad/s for j1–j4, 2.610 for j5–j7). |

**Behavior**: Moves each joint toward the target simultaneously via smooth interpolation. Respects velocity and acceleration limits. Self-collision avoidance prevents entering configurations flagged as self-collision (coarse collision model capsules). [Source: FCI — internal joint impedance controller + self-collision avoidance]

**Returns**: dict with `success` (bool), `final_joint_positions` (list), `collision_event` (bool).

**Errors**:
- `JointLimitViolation` — any target angle outside its respective limit.
- `SelfCollisionViolation` — target configuration would trigger self-collision.
- `ReflexTriggered` — collision reflex during motion.

### 4.4 gripper_home

Calibrates the gripper to find the maximum grasp width. Mimics `franka::Gripper::homing()`. [Source: Franka Gripper API]

**Parameters**: None  
**Behavior**: Moves gripper fingers to fully open position, calibrates max_width. Sets `gripper_width` to 0.08 m and `gripper_state` to 'opened'.  
**Returns**: dict with `success` (bool), `max_width_m` (float).  
**Errors**: `GripperError` — if gripper fails to home (e.g., obstruction).

### 4.5 gripper_move

Opens or closes the gripper to a specified width. Mimics `franka::Gripper::move(width, speed)`. [Source: Franka Gripper API]

**Parameters**:
| Param | Type | Default | Description |
|---|---|---|---|
| `width` | float | required | Target finger distance in metres, range 0.0–0.08. |
| `speed` | float | 0.05 | Movement speed in m/s per finger (max 0.05 m/s per finger = 50 mm/s). [Source: Franka Hand datasheet] |

**Behavior**: Moves gripper fingers to the specified width at the specified speed. Sets `gripper_width` to the resulting width and `gripper_state` to 'moving' then 'opened' or 'closed'. If an object is between the fingers, `is_grasped` remains False and the fingers close to the target width or stop on contact.

**Returns**: dict with `success` (bool), `final_width_m` (float).

**Errors**:
- `WidthOutOfRange` — target width outside [0, max_width].
- `GripperError` — gripper communication failure.

### 4.6 gripper_grasp

Attempts to grasp an object. Mimics `franka::Gripper::grasp(width, speed, force, epsilon_inner, epsilon_outer)`. [Source: Franka Gripper API]

**Parameters**:
| Param | Type | Default | Description |
|---|---|---|---|
| `width` | float | required | Expected object width in metres. The grasp succeeds if the actual object width d satisfies `(width - epsilon_inner) < d < (width + epsilon_outer)`. |
| `speed` | float | 0.03 | Closing speed in m/s per finger. |
| `force` | float | 20.0 | Grasping force in N (max 70 N continuous, 140 N peak). [Source: Franka Hand datasheet] |
| `epsilon_inner` | float | 0.005 | Inner tolerance in m. |
| `epsilon_outer` | float | 0.005 | Outer tolerance in m. |

**Behavior**: Closes the gripper with the specified force. If an object is between the fingers and its width falls within the epsilon window, the grasp is successful: `is_grasped` = True, `grasped_object_id` is set to the ID of the contacted object, `gripper_state` = 'grasping'. The grasped object follows the gripper in subsequent motions. If no object is within the epsilon window, the fingers close and grasp fails.

**Returns**: dict with `success` (bool), `final_width_m` (float), `grasped_object_id` (str or null).

**Errors**:
- `WidthOutOfRange` — target width outside [0, max_width].
- `ForceOutOfRange` — force outside [0, 140].

### 4.7 gripper_stop

Stops any ongoing gripper motion. Mimics `franka::Gripper::stop()`. [Source: Franka Gripper API]

**Parameters**: None  
**Behavior**: Immediately halts gripper movement, holds current force. Sets `gripper_state` to 'closed' or 'opened' depending on current width relative to max_width/2.  
**Returns**: dict with `success` (bool).  
**Errors**: `GripperError`.

### 4.8 release_object

Releases a grasped object by opening the gripper. If `is_grasped` is True, opens gripper to full width (0.08 m), sets `is_grasped` = False, `grasped_object_id` = null, and the object is dropped (physics takes over — object falls to table or other support surface).

**Parameters**:
| Param | Type | Default | Description |
|---|---|---|---|
| `speed` | float | 0.05 | Gripper opening speed. |

**Behavior**: Opens gripper to max_width. The released object is subject to gravity and may roll or settle.  
**Returns**: dict with `success` (bool), `object_released_id` (str).  
**Errors**: `NotGrasping` — if `is_grasped` is False.

### 4.9 check_task_status

Returns the current task evaluation.

**Parameters**: None  
**Behavior**: Evaluates all `success_conditions` for the current task against the scene state. Updates `task_progress` and `task_completed`.  
**Returns**: dict with `task_name`, `task_completed` (bool), `task_progress` (float), `conditions_met` (dict), `conditions_unmet` (dict).  
**Errors**: Never.

### 4.10 reset

Resets the environment to initial conditions for a new episode.

**Parameters**:
| Param | Type | Default | Description |
|---|---|---|---|
| `seed` | int | null | Optional RNG seed for deterministic reset. |

**Behavior**: Resets robot to home joint configuration, gripper to opened, clears all objects to their initial poses (with optional randomisation per placement_initializer), resets step_count and task state. [Source: robosuite `env.reset()`]

**Returns**: dict with initial workspace state.  
**Errors**: None.

## 5. State & Rules

### 5.1 Robot Arm State Machine

The arm transitions through the following states:

```
IDLE → MOVING → IDLE
IDLE → GRASPING → HOLDING
HOLDING → MOVING → HOLDING
HOLDING → RELEASING → IDLE
Any → REFLEX_STOPPED → (requires recovery)
```

- `IDLE`: arm is stationary, no motion command active.
- `MOVING`: arm is executing a `move_to_pose` or `move_to_joint_position` command. No other motion command accepted until movement completes.
- `GRASPING`: arm is executing `gripper_grasp`. Gripper commands are queued.
- `HOLDING`: arm is stationary with an object grasped. `is_grasped` = True.
- `RELEASING`: arm is executing `release_object`.
- `REFLEX_STOPPED`: a collision reflex or safety stop has been triggered. All motion commands are refused until `reset` or `automatic_error_recovery`. [Source: FCI — reflex errors, automaticErrorRecovery]

### 5.2 Gripper State Machine

```
HOMING → OPENED
OPENED → MOVING → OPENED
OPENED → GRASPING → HOLDING (if object detected in epsilon window)
                  → OPENED (if no object)
HOLDING → MOVING → HOLDING (gripper stays closed)
HOLDING → RELEASING → OPENED
Any → STOPPED → OPENED
```

### 5.3 Grasping Rules

- An object is considered "grasped" when both `left_fingerpad` and `right_fingerpad` contact geoms are in contact with the **same** object geom. [Source: robosuite `_check_grasp`]
- Only one object can be grasped at a time.
- A grasped object inherits the end-effector motion: its pose is kinematically coupled to the gripper while grasped.
- When released, the object is decoupled and subject to physics (gravity, contact, friction — Coulomb friction model with default µ=0.5 between object and table).

### 5.4 Collision and Safety Rules

- If estimated external torque `tau_ext_hat_K` exceeds the configured threshold (default: stiffness-dependent, typically 10–20 Nm depending on joint), a `ReflexTriggered` event fires and `collision_status` becomes 'reflex_triggered'. [Source: FCI — reflex thresholds via `setCollisionBehavior`]
- Self-collision: the arm's coarse collision model (capsule primitives) is checked at each physics step. If a self-collision is imminent, motion is stopped with `SelfCollisionViolation`. [Source: FCI — self-collision avoidance]
- Joint limits are enforced as hard constraints: any command that would exceed joint position limits (see RobotArm.joint_positions constraints) is rejected. Velocity limits (2.175 rad/s j1–j4, 2.610 rad/s j5–j7) are enforced as rate limiters during motion generation. [Source: FCI — rate limiters, joint limits]

### 5.5 Workspace Reachability

- The reachable workspace is a sphere of radius 855 mm centered at the robot base (at table height for the flange). [Source: Panda datasheet]
- The table surface is at z=0 in the base frame.
- Objects are initialised at random (x,y) positions within a predefined reachable region on the table (e.g., a 0.4 m × 0.4 m area centered at [0.5, 0] in front of the robot base). [Source: robosuite placement_initializer, Panda workspace centered at [0.515, 0, 0.226] m]

### 5.6 Task Completion Criteria

Each built-in task has specific success conditions evaluated each step by `check_task_status`:

| Task | Success Condition |
|---|---|
| `pick_and_place` | Target object is placed at goal pose (within 2 cm position, 5° orientation tolerance) after being grasped. |
| `peg_in_hole` | Peg is inserted into hole: peg's tip_z is below hole_top_z AND peg's shaft is within 2° of hole axis. |
| `tool_use_screw` | Screwdriver tool is used to turn bolt: bolt rotation >= 2π radians (tightened) AND screwdriver was the grasped tool during tightening. |
| `stack_blocks` | Block A is stably placed on top of Block B: block A bottom_z is within 3 mm of block B top_z, and horizontal offset < 1 cm, and block A is not grasped. |
| `hammer_nail` | Hammer tool strikes nail: nail tip is flush with surface (z offset < 2 mm) and hammer was the tool used for the strike. |

[Source: robosuite task success criteria patterns]

### 5.7 Temporal Rules

- Each episode runs for up to `horizon` (default 500) steps.
- A step = one `move_to_pose`, `move_to_joint_position`, `gripper_grasp`, `gripper_move`, `gripper_home`, or `release_object` call. Motion commands consume one step per call (the internal physics simulation runs multiple substeps to complete the motion within the control cycle).
- Tool calls that perform multi-step physics (e.g., `move_to_pose` which may take several control sub-cycles to reach target) wait until the motion completes before returning.
- The simulation uses a 500 Hz physics timestep and a 20 Hz control frequency, meaning each action call advances physics by 25 substeps (500/20 = 25). [Source: robosuite control_freq convention]

## 6. Reference Data

### REFERENCE_TOOLS — 10 realistic tools

| tool_id | name | mass_kg | category | Description |
|---|---|---|---|---|
| `wrench_01` | Wrench | 0.30 | turning | Adjustable wrench, length ~200 mm |
| `screwdriver_01` | Screwdriver | 0.15 | turning | Flathead screwdriver, length ~150 mm |
| `screwdriver_02` | Screwdriver (Phillips) | 0.15 | turning | #2 Phillips head, length ~150 mm |
| `hammer_01` | Hammer | 0.50 | striking | Claw hammer, head ~300 g |
| `pliers_01` | Pliers | 0.20 | gripping | Slip-joint pliers, length ~160 mm |
| `mallet_01` | Mallet | 0.40 | striking | Rubber mallet, head ~250 g |
| `hex_key_01` | Hex Key (5mm) | 0.03 | turning | 5 mm Allen key, L-shaped |
| `spatula_01` | Spatula | 0.08 | prying | Metal spatula, length ~180 mm |
| `tweezers_01` | Tweezers | 0.01 | gripping | Fine-tip tweezers, length ~120 mm |
| `file_01` | File | 0.12 | prying | Flat metal file, length ~200 mm |

[Source: typical tool masses and dimensions from hardware catalogues]

### REFERENCE_WORKPIECES — 10 manipulation objects

| workpiece_id | name | mass_kg | shape | Typical dimensions |
|---|---|---|---|---|
| `peg_01` | Round Peg | 0.05 | cylinder | Ø20 mm × 80 mm |
| `peg_02` | Square Peg | 0.06 | prism | 20×20×80 mm |
| `block_01` | Block (small) | 0.08 | cube | 40×40×40 mm |
| `block_02` | Block (large) | 0.15 | cuboid | 60×40×40 mm |
| `bolt_01` | Bolt (M8) | 0.02 | cylinder+head | Ø8 mm shaft, head Ø14 mm, length 40 mm |
| `nut_01` | Nut (M8) | 0.01 | hexagon | 12 mm AF, 6 mm thick |
| `washer_01` | Washer (M8) | 0.005 | ring | Ø16 mm outer, Ø8.5 mm inner |
| `nail_01` | Nail | 0.003 | cylinder | Ø2 mm × 50 mm |
| `hole_block_01` | Hole Block | 0.20 | cuboid with hole | 60×60×40 mm, Ø20 mm through-hole |
| `plate_01` | Base Plate | 0.30 | thin cuboid | 150×100×10 mm with threaded holes |

[Source: typical hardware/workpiece specifications]

### JOINT_LIMITS — Panda 7-DOF joint limits (radians)

| Joint | Lower (rad) | Upper (rad) | Max velocity (rad/s) | Max effort (Nm) |
|---|---|---|---|---|
| joint1 | –2.8973 | 2.8973 | 2.175 | 87.0 |
| joint2 | –1.7628 | 1.7628 | 2.175 | 87.0 |
| joint3 | –2.8973 | 2.8973 | 2.175 | 87.0 |
| joint4 | –3.0718 | –0.0698 | 2.175 | 87.0 |
| joint5 | –2.8973 | 2.8973 | 2.610 | 12.0 |
| joint6 | –0.0175 | 3.7525 | 2.610 | 12.0 |
| joint7 | –2.8973 | 2.8973 | 2.610 | 12.0 |

[Source: franka_ros/joint_limits.yaml — Pand URDF joint limits]

### HOME_POSE — Default joint configuration (radians)

| Joint | Angle (rad) |
|---|---|
| joint1 | 0.0 |
| joint2 | –0.785 |
| joint3 | 0.0 |
| joint4 | –2.356 |
| joint5 | 0.0 |
| joint6 | 1.571 |
| joint7 | 0.785 |

[Source: Panda "ready" pose from MoveIt Panda SRDF]

### BUILT_IN_TASKS — Environment tasks

| task_name | Description | num_objects | min_tools |
|---|---|---|---|
| `pick_and_place` | Grasp block_01 and place at target position on plate_01 | 2 objects | 0 |
| `peg_in_hole` | Insert peg_01 into hole_block_01's through-hole | 2 objects | 0 |
| `tool_use_screw` | Use screwdriver_01 to fasten bolt_01 into nut_01 | 3 objects | 1 tool |
| `stack_blocks` | Place block_01 on top of block_02 | 2 objects | 0 |
| `hammer_nail` | Use hammer_01 to drive nail_01 into hole_block_01 | 2 objects | 1 tool |