import bpy
import hashlib
import json
import os
import time
from array import array
import random
from dataclasses import dataclass, field
from math import radians
from mathutils import Vector
from intrinsic_matrix import get_calibration_matrix_K

# NOTE: nothing in this module may touch bpy.data at import time. The addon imports it
# while Blender is registering add-ons, when bpy.data is a restricted placeholder
# (_RestrictData) and e.g. bpy.data.filepath does not exist yet.

# --- CONFIGURATION ---
# Set to True to use the MATRIX representation for head pose, False for Quaternions.
# MATRIX representation is often better for neural networks.
USE_MAT_REPRESENTATION = True

# Output folder, relative to the .blend file
RESULTS_DIR = "//Results"

# --- VARIABILI ---

# Nome del vertex group dell'occhio destro
group_right = "InternoOcchioDestro"
# Nome del vertex group dell'occhio sinistro
group_left = "InternoOcchioSinistro"
# Nome del vertex group di cui eseguire il tracking
landmark_group_name = "LandmarksCompleto"
# Nome dell'oggetto che contiene le posizioni delle camere
camera_positions_object = "SferaCamere"

# Max allowed difference between a camera's precomputed world matrix and the one Blender
# evaluates during generation (see _check_camera_matrices_unchanged).
CAMERA_MATRIX_TOLERANCE = 1e-5

# --- FINE ---


# --- GENERATION CONFIG ---

@dataclass
class GenerationConfig:
    """Every parameter that determines the generated data. JSON-serializable via dataclasses.asdict()."""
    character_name: str
    mediapipe_indices: list
    eye_left_idx: int
    eye_right_idx: int
    character_rig: str
    controller: str
    head_bone_name: str
    larghezza: float
    altezza: float
    body_rig: str | None
    eye_right_object: str | None
    eye_left_object: str | None
    use_testing: bool
    cols: int
    rows: int
    yaw_range: float
    pitch_range: float
    yaw_cols: int
    pitch_cols: int
    max_gaze_rand: float
    max_head_rand: float
    gaze_uniform_sampling: bool
    render: bool
    pre_pose: bool
    use_mat_representation: bool
    seed: int
    addon_version: str


def build_config(props, addon_version, seed=None):
    """Builds a GenerationConfig from the addon panel properties (scene.cs_props)."""
    import config as character_config

    human = props.human
    mediapipe = character_config.loadMediaPipeIndex(human)
    eye_center = character_config.loadEyeCenter(human)
    analysis_setup = character_config.loadAnalysisSetup(human)
    if mediapipe is None or eye_center is None or analysis_setup is None:
        raise ValueError(
            f"Character '{human}' is not supported by config.py (expected 'mb_male', 'mb_female' "
            f"or a name ending with '_head_lod0_mesh'). Check the Mesh field in the panel.")
    left_eye, right_eye = eye_center
    char_rig, controller, head_bone, larghezza, altezza, body_rig = analysis_setup

    if human.endswith("_head_lod0_mesh"):
        prefix = human.removesuffix("_head_lod0_mesh")
        eye_right_obj = prefix + "_eyeRight_lod0_mesh"
        eye_left_obj = prefix + "_eyeLeft_lod0_mesh"
    else:
        eye_right_obj = None
        eye_left_obj = None

    if seed is None:
        seed = random.SystemRandom().randrange(2 ** 32)

    return GenerationConfig(
        character_name=human,
        mediapipe_indices=list(mediapipe),
        eye_left_idx=left_eye,
        eye_right_idx=right_eye,
        character_rig=char_rig,
        controller=controller,
        head_bone_name=head_bone,
        larghezza=larghezza,
        altezza=altezza,
        body_rig=body_rig,
        eye_right_object=eye_right_obj,
        eye_left_object=eye_left_obj,
        use_testing=props.use_testing,
        cols=props.col,
        rows=props.row,
        yaw_range=props.yaw,
        pitch_range=props.pitch,
        yaw_cols=props.yaw_steps,
        pitch_cols=props.pitch_steps,
        max_gaze_rand=props.gaze_randomness,
        max_head_rand=props.head_randomness,
        gaze_uniform_sampling=props.gaze_uniform_sampling,
        render=props.render,
        pre_pose=props.pre_pose,
        use_mat_representation=USE_MAT_REPRESENTATION,
        seed=seed,
        addon_version=addon_version,
    )


def default_results_dir():
    """Returns the //Results folder next to the .blend file, creating it if needed.
    Every run gets its own subfolder (see runstore.py)."""
    if not bpy.data.filepath:
        raise RuntimeError(
            "The .blend file has never been saved: results are written next to it (//Results). "
            "Save the file, then press Generate Dataset again.")
    results_dir = bpy.path.abspath(RESULTS_DIR)
    os.makedirs(results_dir, exist_ok=True)
    return results_dir


# --- HELPER FUNCTIONS ---
def collect_group_indices(obj, group_name):
    """Finds all vertex indices belonging to a specific vertex group."""
    group = obj.vertex_groups.get(group_name)
    if group is None:
        raise Exception(f"Vertex group '{group_name}' not found in object {obj.name}")
    return [v.index for v in obj.data.vertices if any(g.group == group.index and g.weight == 1 for g in v.groups)]


def compute_group_center_world(obj_eval, mesh_eval, indices):
    """Calculates the average world coordinate for a list of vertex indices."""
    if not indices:
        return None
    coords = [obj_eval.matrix_world @ mesh_eval.vertices[i].co for i in indices]
    return sum(coords, Vector((0, 0, 0))) / len(coords)


def get_head_pose_relative_to_camera(camera_matrix_world, armature, bone_name):
    """
    Calculates the head's rotation relative to a camera, given the camera's world matrix.
    Returns the normalized quaternion, the 9D representation and the translation vector.
    """
    bone = armature.pose.bones.get(bone_name)
    if not bone:
        # This check is now also done at the start of the script
        return None, None, None

    # Calculate the bone's transformation matrix in camera space
    bone_world_matrix = armature.matrix_world @ bone.matrix
    bone_in_camera_space = camera_matrix_world.inverted() @ bone_world_matrix

    # --- Extract Quaternion ---
    q = bone_in_camera_space.to_quaternion()
    # Normalize and enforce sign convention to avoid ambiguity (q == -q)
    if q.w < 0:
        q = -q

    # --- Extract rotation matrix---
    rot_matrix = bone_in_camera_space.to_3x3()
    representation_9d = list(rot_matrix.col[0]) + list(rot_matrix.col[1]) + list(rot_matrix.col[2])

    # --- Extract translation vector---
    tvec = bone_in_camera_space.to_translation()

    return q, representation_9d, tvec


def project_to_camera_view(view, coord):
    """
    Same result as bpy_extras.object_utils.world_to_camera_view(scene, camera, coord), but
    uses the matrices precomputed in CameraView instead of reading the camera object, so all
    camera positions can be projected without moving the camera. The arithmetic mirrors the
    Blender implementation step by step, so the output is bit-identical.
    """
    co_local = view.matrix_world_normalized_inv @ coord
    z = -co_local.z

    frame = view.frame
    if not view.is_ortho:
        if z == 0.0:
            return Vector((0.5, 0.5, 0.0))
        else:
            frame = [-(v / (v.z / z)) for v in frame]

    min_x, max_x = frame[2].x, frame[1].x
    min_y, max_y = frame[1].y, frame[0].y

    x = (co_local.x - min_x) / (max_x - min_x)
    y = (co_local.y - min_y) / (max_y - min_y)

    return Vector((x, y, z))


def get_vertex_group_indexes(character, landmark_group):

    umano = bpy.data.objects.get(character)
    vg = umano.vertex_groups.get(landmark_group)
    if vg is None:
        raise NameError(f"Vertex group '{landmark_group}' not found on '{character}'. Did you run Setup Character?")
    landmark_indices = []

    for v in umano.data.vertices:
        for g in v.groups:
            if g.group == vg.index:
                landmark_indices.append(v.index)

    return landmark_indices

def get_single_vgroup_vertex_world_coords(character, vgroup):

    obj = bpy.data.objects.get(character)

    # Risolvi il vertex group a partire dal nome o dall'oggetto
    if isinstance(vgroup, str):
        if vgroup not in obj.vertex_groups:
            raise ValueError(f"Vertex group '{vgroup}' non trovato su '{obj.name}'.")
        vg = obj.vertex_groups[vgroup]
    else:
        vg = vgroup
        # Verifica che appartenga alla mesh
        if vg.name not in obj.vertex_groups:
            raise ValueError(f"Il vertex group '{vg.name}' non appartiene a '{obj.name}'.")

    vg_index = vg.index

    # Trova gli indici dei vertici che hanno peso > 0 in questo gruppo
    indices = [
        v.index
        for v in obj.data.vertices
        if any(g.group == vg_index and g.weight > 0.0 for g in v.groups)
    ]

    if len(indices) != 1:
        raise ValueError(
            f"Atteso 1 vertice nel gruppo '{vg.name}', trovati {len(indices)}."
        )

    v = obj.data.vertices[indices[0]]
    world_co = obj.matrix_world @ v.co
    return world_co

def moveRandom(coord, ceil, rng):
    range = rng.uniform(-ceil,ceil)
    return coord * (1 + range)


# --- SAMPLING ---
# Every random draw comes from a generator seeded with (config.seed, what is being sampled),
# never from the global `random` state. The same config therefore always yields the same
# poses, regardless of which process computes them or in which order (needed to split
# the work across processes and to resume an interrupted run).

def compute_head_positions(config):
    """(yaw, pitch, roll) in degrees for every head pose, shared by all cameras."""
    rng = random.Random(f"{config.seed}:head")
    yaw_min, pitch_min = -config.yaw_range / 2, -config.pitch_range / 2
    yaw_step = config.yaw_range / (config.yaw_cols - 1) if config.yaw_cols > 1 else 0
    pitch_step = config.pitch_range / (config.pitch_cols - 1) if config.pitch_cols > 1 else 0
    return [(moveRandom(yaw_min + yaw_col * yaw_step, config.max_head_rand, rng),
             moveRandom(pitch_min + pitch_col * pitch_step, config.max_head_rand, rng), 0)
            for yaw_col in range(config.yaw_cols) for pitch_col in range(config.pitch_cols)]


def compute_gaze_positions(config, head_idx):
    """CTRL eye controller locations for every gaze sample of one head pose (rows * cols, row-major)."""
    rng = random.Random(f"{config.seed}:gaze:{head_idx}")
    larghezza, altezza = config.larghezza, config.altezza
    x_min, y_min = -larghezza / 2, -altezza / 2
    if config.gaze_uniform_sampling:
        # Uniform random sampling: cols * rows samples over [-larghezza/2, larghezza/2] x [-altezza/2, altezza/2]
        return [(rng.uniform(x_min, x_min + larghezza), rng.uniform(y_min, y_min + altezza), 0)
                for _ in range(config.cols * config.rows)]
    # Grid-based sampling with randomness
    x_step = larghezza / (config.cols - 1) if config.cols > 1 else 0
    y_step = altezza / (config.rows - 1) if config.rows > 1 else 0
    return [(moveRandom(x_min + col * x_step, config.max_gaze_rand, rng),
             moveRandom(y_min + row * y_step, config.max_gaze_rand, rng), 0)
            for row in range(config.rows) for col in range(config.cols)]


# --- MAIN SCRIPT LOGIC ---

@dataclass
class CameraView:
    """One camera position on the sphere, with the matrices needed to project onto it."""
    position: Vector
    matrix_world: object
    matrix_world_inv: object             # for head pose (camera.matrix_world.inverted())
    matrix_world_normalized_inv: object  # for projection (as world_to_camera_view does)
    rotation_inv: object                 # for the gaze vector (matrix_world.inverted().to_3x3())
    frame: list                          # camera.data.view_frame(scene)[:3]
    is_ortho: bool


@dataclass
class GenerationContext:
    """Blender objects and precomputed data shared by every work unit of a run."""
    config: GenerationConfig
    scene: object
    camera: object
    obj: object
    obj_eye_right: object
    obj_eye_left: object
    head_armature: object
    pose_controller: object
    head_controller: object
    rig_inst: object
    dna_wm_props: object
    camera_positions: list
    landmark_indices: list
    pupil_right_indices: list
    pupil_left_indices: list
    landmark_map: dict
    pupil_right_map: dict
    pupil_left_map: dict
    right_eye_center_indices: list
    left_eye_center_indices: list
    width: float
    height: float
    fx: float
    fy: float
    cx: float
    cy: float
    head_positions: list
    original_camera_location: Vector
    depsgraph: object = None
    cameras: list = field(default_factory=list)
    # Index into `cameras` of where the camera object currently is
    current_camera_idx: int = -1
    # Where renders are written (only used when config.render is True)
    png_dir: str = None


def _character_dna_module(submodule):
    """A submodule of the character_dna extension, whichever repository it was installed from
    (e.g. bl_ext.user_default.character_dna or bl_ext.polyhammer.character_dna_pro), or None."""
    import importlib
    for addon in bpy.context.preferences.addons:
        if "character_dna" in addon.module.lower():
            try:
                return importlib.import_module(f"{addon.module}.{submodule}")
            except ImportError:
                continue
    return None


def character_dna_rig_instances():
    """The character_dna rig instances of the current scene (empty if character_dna is not installed)."""
    constants = _character_dna_module("constants")
    if constants is None:
        return []
    scene_props = getattr(bpy.context.scene, constants.ToolInfo.NAME, None)
    return list(scene_props.rig_instance_list) if scene_props else []


def set_dna_dir(dna_dir):
    """Points the DNA files of every rig instance to dna_dir (same file names). Used when the
    scene was moved to another machine and the DNA files are in a different folder."""
    for rig_inst in character_dna_rig_instances():
        for attr in ("head_dna_file_path", "body_dna_file_path"):
            old = getattr(rig_inst, attr)
            if old:
                new = os.path.join(os.path.abspath(dna_dir), os.path.basename(bpy.path.abspath(old)))
                setattr(rig_inst, attr, new)
                print(f"[Gaze Dataset Creator] {rig_inst.name} {attr}: {new}")


def _use_dna_files_next_to_blend(rig_inst):
    """
    If a DNA file path saved in the rig instance does not exist on this machine (e.g. an absolute
    path of the computer where the scene was made) but a file with the same name is next to the
    .blend file, use that one. Lets a folder with the .blend and its DNA files be moved anywhere.
    """
    blend_dir = os.path.dirname(bpy.data.filepath)
    if not blend_dir:
        return
    for component, attr in (("head", "head_dna_file_path"), ("body", "body_dna_file_path")):
        path = getattr(rig_inst, attr, "")
        if not path or getattr(rig_inst, f"{component}_valid", True):
            continue
        candidate = os.path.join(blend_dir, os.path.basename(bpy.path.abspath(path)))
        if os.path.isfile(candidate):
            setattr(rig_inst, attr, candidate)
            print(f"[Gaze Dataset Creator] {component} DNA file not found at '{path}': "
                  f"using '{candidate}' next to the .blend file. The character_dna warning printed while "
                  f"loading the file (\"...is not a file. The Rig Instance ... will not be initialized\") "
                  f"refers to the old path and can be ignored: the rig is initialized with this file.")


def prepare(config):
    """Looks up and validates every Blender object the run needs. Does not modify the scene
    except for switching the eye controller armature to Pose Mode."""
    scene = bpy.context.scene
    camera = scene.camera

    if config.use_testing:
        camera_positions_group = "FixedCamera"
    else:
        camera_positions_group = "PosizioniCamera"

    # --- 1. GET BLENDER OBJECTS (with safety checks) ---
    print("Step 1: Verifying objects in the scene...")
    obj = bpy.data.objects.get(config.character_name)
    if not obj:
        raise NameError(
            f"Character mesh '{config.character_name}' not found. Please check the name in the CONFIGURATION section.")

    armatureController = bpy.data.objects.get(config.character_rig)
    if not armatureController:
        raise NameError(f"Controller armature '{config.character_rig}' not found.")

    head_armature_name = config.body_rig if config.body_rig is not None else config.character_rig
    head_armature = bpy.data.objects.get(head_armature_name)
    if not head_armature:
        raise NameError(f"Head armature '{head_armature_name}' not found.")

    obj_eye_right = bpy.data.objects.get(config.eye_right_object) if config.eye_right_object else None
    obj_eye_left  = bpy.data.objects.get(config.eye_left_object)  if config.eye_left_object  else None
    if config.eye_right_object and not obj_eye_right:
        raise NameError(f"Eye right mesh '{config.eye_right_object}' not found.")
    if config.eye_left_object and not obj_eye_left:
        raise NameError(f"Eye left mesh '{config.eye_left_object}' not found.")

    sfera = bpy.data.objects.get(camera_positions_object)
    if not sfera:
        raise NameError(f"Sphere '{camera_positions_object}' for camera positions not found.")

    # scene.camera is the scene's *active* camera, not "the object named Camera": it is
    # None when no camera was ever set as active (or the active one was deleted), even if
    # camera objects exist in the file. Without this check the run fails much later with
    # an opaque "'NoneType' object has no attribute 'data'" in get_calibration_matrix_K.
    camera_objects = [o.name for o in bpy.data.objects if o.type == 'CAMERA']
    if camera is None:
        raise RuntimeError(
            f"Scene '{scene.name}' has no active camera (scene.camera is None).\n"
            f"  Camera objects in this file: {camera_objects or 'none'}\n"
            f"  Fix: select the camera and press Ctrl+Numpad0 (View > Cameras > Set Active Object as Camera), "
            f"or set it in Properties > Scene > Camera, then press Generate Dataset again."
        )
    if camera.type != 'CAMERA':
        raise TypeError(f"Scene active camera '{camera.name}' is of type '{camera.type}', expected 'CAMERA'.")
    print(f"  Scene: '{scene.name}', active camera: '{camera.name}' (camera objects in file: {camera_objects})")
    print("...all objects found.")

    # --- 2. SETUP POSE MODE and BONES ---
    print("Step 2: Setting up pose mode and bones...")
    bpy.context.view_layer.objects.active = armatureController
    if bpy.context.object.mode != 'POSE':
        bpy.ops.object.mode_set(mode='POSE')

    poseController = armatureController.pose.bones.get(config.controller)
    if not poseController:
        raise NameError(f"Pose bone '{config.controller}' not found in armature '{config.character_rig}'.")

    # For MetaHuman: find the character_dna rig instance that drives mesh deformation.
    # The character_dna addon intercepts interactive bone moves via depsgraph_update_post,
    # but that handler is bypassed during renders and Python-initiated updates.
    # We must call inst.evaluate(component="head") explicitly after setting bone location.
    #
    # IMPORTANT: character_dna's post_render handler sets evaluate_dependency_graph=False
    # to suppress the depsgraph listener during render cleanup. That flag is restored by a
    # deferred timer — but that timer never fires while our generation loop is running.
    # As a result, every rig_inst.evaluate() after the FIRST render is silently a no-op,
    # freezing the eye bones at whatever position the first evaluate() left them.
    # Fix: we cache the window-manager props and force the flag True before each call.
    rig_inst = None
    _dna_wm_props = None
    _dna_utils = _character_dna_module("utilities")
    for _ri in character_dna_rig_instances():
        if _ri.face_board and _ri.face_board.name == config.character_rig:
            rig_inst = _ri
            break
    if rig_inst is not None and _dna_utils is not None:
        _dna_wm_props = _dna_utils.get_addon_window_manager_properties()

    # For MetaHuman characters, rig_inst is mandatory: without it CTRL_C_eye changes
    # never reach the mesh and the entire dataset is silently generated with fixed eyes.
    # Fail loudly here rather than producing quietly wrong data.
    # If this fires, open the face_gui in the viewport (select it, enter Pose Mode)
    # to force character_dna to register the rig instance, then retry.
    is_metahuman = config.character_name.endswith("_head_lod0_mesh")
    if is_metahuman and rig_inst is None:
        raise RuntimeError(
            f"[Gaze Dataset Creator] character_dna rig instance not found for '{config.character_rig}'.\n"
            f"  character_dna is not installed/enabled, or has not yet registered this rig.\n"
            f"  Fix: select '{config.character_rig}' in the viewport, enter Pose Mode once, "
            f"then press Generate Dataset again."
        )
    if rig_inst is not None:
        _use_dna_files_next_to_blend(rig_inst)
        # Without its DNA files the rig instance is never initialized and evaluate() silently
        # does nothing: the eyes would stay still for the whole dataset.
        for component, path_attr in (("head", "head_dna_file_path"), ("body", "body_dna_file_path")):
            if getattr(rig_inst, f"{component}_valid", True):
                continue
            path = getattr(rig_inst, path_attr, "")
            raise RuntimeError(
                f"[Gaze Dataset Creator] The {component} DNA file of rig instance '{rig_inst.name}' was not found:\n"
                f"  path: '{path}' -> '{bpy.path.abspath(path) if path else ''}'\n"
                f"  It was not found next to the .blend file either. Without it character_dna cannot move the eyes.\n"
                f"  Fix: put the DNA file next to the .blend file, set the {component.capitalize()} DNA File in the "
                f"character_dna panel, or use run_headless.py --dna-dir <folder with the .dna files>.")
        print(f"[Gaze Dataset Creator] character_dna rig instance found: OK")
    else:
        print(f"[Gaze Dataset Creator] character_dna not present, skipping DNA evaluation (MB Lab mode)")

    headController = head_armature.pose.bones.get(config.head_bone_name)
    if not headController:
        raise NameError(f"Head bone '{config.head_bone_name}' not found in armature '{head_armature_name}'.")
    print("...setup complete.")

    # --- 3. PRE-CALCULATE DATA ---
    # Get camera positions from the sphere's vertex group
    camera_group = sfera.vertex_groups.get(camera_positions_group)
    if camera_group is None:
        raise NameError(
            f"Vertex group '{camera_positions_group}' not found on '{camera_positions_object}'. Did you run Setup Sphere?")
    group_idx = camera_group.index
    vertici_gruppo = [(v.index, sfera.matrix_world @ v.co) for v in sfera.data.vertices if
                      any(g.group == group_idx for g in v.groups)]
    if not vertici_gruppo:
        raise ValueError(
            f"No vertices found in group '{camera_positions_group}' on sphere '{camera_positions_object}'.")

    landmark_indices_base = get_vertex_group_indexes(config.character_name, landmark_group_name)

    # Pupil landmark indices from eye meshes (empty for MB Lab)
    if obj_eye_right and obj_eye_left:
        pupil_right_indices_base = get_vertex_group_indexes(config.eye_right_object, "PupillaDestra")
        pupil_left_indices_base  = get_vertex_group_indexes(config.eye_left_object,  "PupillaSinistra")
    else:
        pupil_right_indices_base = []
        pupil_left_indices_base  = []

    # Split mediapipe indices: face first, then right pupil, then left pupil
    mediapipe_indices_list = config.mediapipe_indices
    n_face  = len(landmark_indices_base)
    n_right = len(pupil_right_indices_base)
    landmark_map    = dict(zip(landmark_indices_base,    mediapipe_indices_list[:n_face]))
    pupil_right_map = dict(zip(pupil_right_indices_base, mediapipe_indices_list[n_face:n_face + n_right]))
    pupil_left_map  = dict(zip(pupil_left_indices_base,  mediapipe_indices_list[n_face + n_right:]))

    # Eye center indices: from eye mesh if available, else from face mesh
    eye_center_obj_right = obj_eye_right if obj_eye_right else obj
    eye_center_obj_left  = obj_eye_left  if obj_eye_left  else obj
    right_eye_center_indices_base = collect_group_indices(eye_center_obj_right, group_right)
    left_eye_center_indices_base  = collect_group_indices(eye_center_obj_left,  group_left)

    # Camera intrinsics only depend on lens/sensor/resolution, never on camera
    # position, head pose, or gaze — constant for the whole run.
    render = scene.render
    width = render.resolution_x * render.resolution_percentage / 100
    height = render.resolution_y * render.resolution_percentage / 100
    fx, fy, cx, cy, skew = get_calibration_matrix_K(camera)
    print("...pre-calculation complete.")

    return GenerationContext(
        config=config,
        scene=scene,
        camera=camera,
        obj=obj,
        obj_eye_right=obj_eye_right,
        obj_eye_left=obj_eye_left,
        head_armature=head_armature,
        pose_controller=poseController,
        head_controller=headController,
        rig_inst=rig_inst,
        dna_wm_props=_dna_wm_props,
        camera_positions=vertici_gruppo,
        landmark_indices=landmark_indices_base,
        pupil_right_indices=pupil_right_indices_base,
        pupil_left_indices=pupil_left_indices_base,
        landmark_map=landmark_map,
        pupil_right_map=pupil_right_map,
        pupil_left_map=pupil_left_map,
        right_eye_center_indices=right_eye_center_indices_base,
        left_eye_center_indices=left_eye_center_indices_base,
        width=width,
        height=height,
        fx=fx,
        fy=fy,
        cx=cx,
        cy=cy,
        head_positions=compute_head_positions(config),
        original_camera_location=camera.location.copy(),
    )


def _move_camera(ctx, cam_idx):
    ctx.camera.location = ctx.camera_positions[cam_idx][1]
    bpy.context.view_layer.update()
    ctx.current_camera_idx = cam_idx


def precompute_cameras(ctx):
    """
    Visits every camera position once and stores the matrices needed to project onto it.

    The camera's world matrix depends only on its location and on its Track-To target
    (the character mesh's object origin), neither of which changes with head or gaze pose
    (bone rotations deform the mesh but do not move its origin). So each position's matrix
    is computed once here instead of moving the camera for every sample, and every pose is
    evaluated once and projected onto all cameras (multi-view). This assumption is checked
    during generation by _check_camera_matrices_unchanged.
    """
    frame = list(ctx.camera.data.view_frame(scene=ctx.scene)[:3])
    is_ortho = ctx.camera.data.type == 'ORTHO'
    ctx.cameras = []
    for cam_idx, (_v_idx, position) in enumerate(ctx.camera_positions):
        _move_camera(ctx, cam_idx)
        mw = ctx.camera.matrix_world.copy()
        ctx.cameras.append(CameraView(
            position=position,
            matrix_world=mw,
            matrix_world_inv=mw.inverted(),
            matrix_world_normalized_inv=mw.normalized().inverted(),
            rotation_inv=mw.inverted().to_3x3(),
            frame=frame,
            is_ortho=is_ortho,
        ))


def _check_camera_matrices_unchanged(ctx):
    """Fails loudly if posing the character moved the camera (see precompute_cameras)."""
    expected = ctx.cameras[ctx.current_camera_idx].matrix_world
    actual = ctx.camera.matrix_world
    diff = max(abs(actual[r][c] - expected[r][c]) for r in range(4) for c in range(4))
    if diff > CAMERA_MATRIX_TOLERANCE:
        raise RuntimeError(
            f"Camera world matrix changed while posing the character (max difference {diff:.2e}).\n"
            f"  Generation evaluates each pose once and projects it onto precomputed camera matrices,\n"
            f"  which requires the camera's Track-To target ('{ctx.config.character_name}' object origin)\n"
            f"  not to move with head/eye poses. Check the camera constraints and the mesh parenting.")


def _evaluate_pose(ctx, gaze_position):
    """Applies the eye controller location and makes the evaluated meshes reflect the current pose."""
    ctx.pose_controller.location = gaze_position
    bpy.context.view_layer.update()
    if ctx.rig_inst is not None:
        # MetaHuman: trigger character_dna evaluation so the mesh
        # (eyeballs, eyelids, expressions) actually follows CTRL_C_eye.
        # Without this call the depsgraph_update_post handler is bypassed.
        #
        # character_dna's post_render handler sets evaluate_dependency_graph=False
        # and schedules a timer to restore it.  That timer never fires during
        # our loop, so every evaluate() after the first render would be a no-op.
        # Force the flag back to True so our call is never silently skipped.
        if ctx.dna_wm_props is not None and not ctx.dna_wm_props.evaluate_dependency_graph:
            ctx.dna_wm_props.evaluate_dependency_graph = True
        ctx.rig_inst.evaluate(component="head")
        # evaluate() writes new bone/shape-key values but does not itself
        # propagate them into the evaluated mesh: reading obj_eval.data right
        # after would still return the PREVIOUS sample's mesh (verified: a
        # one-sample lag). A second, cheap view_layer.update() — not another
        # full evaluate() — is enough to make the read below reflect this sample.
        bpy.context.view_layer.update()


def _read_pose_world(ctx):
    """Reads the current pose in world space: average gaze direction and landmark coordinates."""
    obj_eval = ctx.obj.evaluated_get(ctx.depsgraph)
    mesh_eval = obj_eval.data

    if ctx.obj_eye_right and ctx.obj_eye_left:
        obj_eye_right_eval = ctx.obj_eye_right.evaluated_get(ctx.depsgraph)
        mesh_eye_right_eval = obj_eye_right_eval.data
        obj_eye_left_eval = ctx.obj_eye_left.evaluated_get(ctx.depsgraph)
        mesh_eye_left_eval = obj_eye_left_eval.data
    else:
        obj_eye_right_eval = obj_eval
        mesh_eye_right_eval = mesh_eval
        obj_eye_left_eval = obj_eval
        mesh_eye_left_eval = mesh_eval

    # Gaze vector in world space
    right_eye_pupil = obj_eye_right_eval.matrix_world @ mesh_eye_right_eval.vertices[ctx.config.eye_right_idx].co
    left_eye_pupil = obj_eye_left_eval.matrix_world @ mesh_eye_left_eval.vertices[ctx.config.eye_left_idx].co
    right_eye_center = compute_group_center_world(obj_eye_right_eval, mesh_eye_right_eval, ctx.right_eye_center_indices)
    left_eye_center = compute_group_center_world(obj_eye_left_eval, mesh_eye_left_eval, ctx.left_eye_center_indices)

    right_gaze_vector = (right_eye_pupil - right_eye_center).normalized() if right_eye_center else Vector(
        (0, 0, 1))
    left_gaze_vector = (left_eye_pupil - left_eye_center).normalized() if left_eye_center else Vector(
        (0, 0, 1))
    average_gaze_vector = ((right_gaze_vector + left_gaze_vector) * 0.5).normalized()

    # Landmarks in world space: face, then right pupil, then left pupil (same order as the header)
    landmarks_world = [obj_eval.matrix_world @ mesh_eval.vertices[vi].co for vi in ctx.landmark_indices]
    landmarks_world += [obj_eye_right_eval.matrix_world @ mesh_eye_right_eval.vertices[vi].co for vi in ctx.pupil_right_indices]
    landmarks_world += [obj_eye_left_eval.matrix_world @ mesh_eye_left_eval.vertices[vi].co for vi in ctx.pupil_left_indices]

    return average_gaze_vector, landmarks_world


def _build_row(ctx, view, head_pose, average_gaze_vector, landmarks_world):
    """One CSV row: the current pose seen from one camera."""
    head_quat, head_mat, head_tvec = head_pose
    gaze_cam_space = (view.rotation_inv @ average_gaze_vector).normalized()

    data_row = [f"{gaze_cam_space.x:.6f}", f"{gaze_cam_space.y:.6f}", f"{gaze_cam_space.z:.6f}"]

    if head_tvec is not None:  # Add translation vector to data row
        data_row.extend([f"{head_tvec.x:.6f}", f"{head_tvec.y:.6f}", f"{head_tvec.z:.6f}"])
    else:
        data_row.extend(["0.0", "0.0", "0.0"])  # We add placeholders if tvec is None

    # Add camera intrinsics to data row
    data_row.extend([f"{ctx.width}", f"{ctx.height}", f"{ctx.fx:.6f}", f"{ctx.fy:.6f}", f"{ctx.cx:.6f}", f"{ctx.cy:.6f}"])

    if ctx.config.use_mat_representation:
        data_row.extend([f"{val:.6f}" for val in head_mat])
    else:
        data_row.extend(
            [f"{head_quat.w:.6f}", f"{head_quat.x:.6f}", f"{head_quat.y:.6f}", f"{head_quat.z:.6f}"])

    # Project landmarks to 2D
    for world_coord in landmarks_world:
        projected = project_to_camera_view(view, world_coord)
        pixel_x = projected.x * ctx.width
        pixel_y = (1 - projected.y) * ctx.height
        data_row.extend([f"{pixel_x:.3f}", f"{pixel_y:.3f}"])

    return data_row


def build_header(ctx):
    headers = ['gaze_x', 'gaze_y', 'gaze_z', 'head_tvec_x', 'head_tvec_y', 'head_tvec_z', 'width', 'height', 'fx', 'fy', 'cx', 'cy']
    if ctx.config.use_mat_representation:
        headers.extend([f'head_mat_{i}' for i in range(1, 10)])
    else:
        headers.extend(['head_qw', 'head_qx', 'head_qy', 'head_qz'])
    for blender_idx in ctx.landmark_indices:
        mediapipe_idx = ctx.landmark_map[blender_idx]
        headers.extend([f"{mediapipe_idx}_x", f"{mediapipe_idx}_y"])
    for blender_idx in ctx.pupil_right_indices:
        mediapipe_idx = ctx.pupil_right_map[blender_idx]
        headers.extend([f"{mediapipe_idx}_x", f"{mediapipe_idx}_y"])
    for blender_idx in ctx.pupil_left_indices:
        mediapipe_idx = ctx.pupil_left_map[blender_idx]
        headers.extend([f"{mediapipe_idx}_x", f"{mediapipe_idx}_y"])
    return headers


def _set_head_rotation(ctx, yaw, pitch, roll):
    """
    Rotates the head bone by yaw and pitch (degrees) from its rest pose. Positive yaw turns the
    head to the character's left, positive pitch raises the chin.

    The MetaHuman head bone's local axes are X vertical (along the neck), Y along the viewing
    direction and Z ear to ear, pointing to the character's right: yaw is a rotation about X,
    pitch about Z. Mode 'ZYX' applies pitch first and then yaw about the vertical axis, so the
    head turns and nods with no roll at any combination. Until addon 4.2.0 yaw was applied
    about Y (a roll) and pitch about X (a turn), and the head never nodded.
    """
    head = ctx.head_controller
    if ctx.config.character_name.endswith("_head_lod0_mesh"):
        head.rotation_mode = 'ZYX'
        head.rotation_euler = (radians(yaw), radians(roll), radians(pitch))
    else:  # MB-Lab (obsolete): mapping left as it was, not verified
        head.rotation_mode = 'XYZ'
        head.rotation_euler = (radians(pitch), radians(yaw), radians(roll))


def _render(ctx, cam_idx, filename):
    _move_camera(ctx, cam_idx)
    ctx.scene.render.filepath = os.path.join(ctx.png_dir, filename)
    bpy.ops.render.render(write_still=True)


def process_unit(ctx, head_idx, gaze_row):
    """
    Work unit: one head pose x one row of the gaze grid (config.cols samples), seen from
    every camera. Each pose is evaluated once and projected onto all cameras.
    Returns one list of CSV rows per camera, in camera order.
    """
    config = ctx.config
    _set_head_rotation(ctx, *ctx.head_positions[head_idx])
    # No update here: let the update in _evaluate_pose cover both head and eyes

    # One render per camera per head pose, before posing the eyes
    if config.render and config.pre_pose and gaze_row == 0:
        for cam_idx in range(len(ctx.cameras)):
            _render(ctx, cam_idx, f"cam{cam_idx}_head{head_idx}.png")

    first_sample = gaze_row * config.cols
    gaze_positions = compute_gaze_positions(config, head_idx)[first_sample:first_sample + config.cols]

    rows_by_camera = [[] for _ in ctx.cameras]
    # Head pose relative to each camera does not depend on gaze: computed once per unit
    head_poses = None

    for offset, gaze_position in enumerate(gaze_positions):
        sample_idx = first_sample + offset
        _evaluate_pose(ctx, gaze_position)

        if head_poses is None:
            _check_camera_matrices_unchanged(ctx)
            head_poses = [get_head_pose_relative_to_camera(view.matrix_world, ctx.head_armature, config.head_bone_name)
                          for view in ctx.cameras]

        average_gaze_vector, landmarks_world = _read_pose_world(ctx)

        for cam_idx, view in enumerate(ctx.cameras):
            if config.render and not config.pre_pose:
                _render(ctx, cam_idx, f"cam{cam_idx}_head{head_idx}_pose{sample_idx}.png")
            rows_by_camera[cam_idx].append(
                _build_row(ctx, view, head_poses[cam_idx], average_gaze_vector, landmarks_world))

    return rows_by_camera


def _restore_scene(ctx):
    """Restores character_dna auto-evaluation, the neutral pose and the camera location.
    Runs after success and after errors alike."""
    # Restore character_dna's automatic evaluation so the rig responds normally to
    # interactive posing in the viewport again.
    if ctx.rig_inst is not None:
        ctx.rig_inst.auto_evaluate = True

    # --- CLEANUP: reset rig to neutral pose ---
    # After generation the CTRL_C_eye and head bone are left at the last sampled position
    # (typically an extreme corner / rotation). This causes the character to look wrong in
    # the viewport after the run. Reset everything and re-evaluate so the scene is tidy.
    try:
        ctx.camera.location = ctx.original_camera_location
        ctx.pose_controller.location = (0.0, 0.0, 0.0)
        ctx.head_controller.rotation_mode = 'XYZ'
        ctx.head_controller.rotation_euler = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()
        if ctx.rig_inst is not None:
            if ctx.dna_wm_props is not None:
                ctx.dna_wm_props.evaluate_dependency_graph = True
                ctx.dna_wm_props.is_rendering = False
            ctx.rig_inst.evaluate(component="head")
        print("[Gaze Dataset Creator] Rig reset to neutral pose.")
    except Exception as _cleanup_err:
        print(f"[Gaze Dataset Creator] Cleanup warning: {_cleanup_err}")


def _rounded(values, digits=6):
    return [round(v, digits) for v in values]


def _mesh_geometry_hash(obj):
    """Hash of the mesh's rest-pose vertex coordinates (not affected by bone poses)."""
    coords = array("f", [0.0]) * (len(obj.data.vertices) * 3)
    obj.data.vertices.foreach_get("co", coords)
    return hashlib.sha1(coords.tobytes()).hexdigest()[:16]


def scene_info(ctx):
    """
    Everything in the scene, besides GenerationConfig, that determines the generated data.
    Stored in the run manifest: a run can only be resumed on a scene that matches it.
    Requires precompute_cameras(ctx). JSON-compatible (lists, rounded floats).
    """
    cam = ctx.camera.data
    render = ctx.scene.render
    meshes = [o for o in (ctx.obj, ctx.obj_eye_right, ctx.obj_eye_left) if o is not None]
    return {
        "camera": {
            "type": cam.type, "lens": round(cam.lens, 6), "sensor_fit": cam.sensor_fit,
            "sensor_width": round(cam.sensor_width, 6), "sensor_height": round(cam.sensor_height, 6),
            "shift_x": round(cam.shift_x, 6), "shift_y": round(cam.shift_y, 6), "ortho_scale": round(cam.ortho_scale, 6),
        },
        "render": {
            "resolution_x": render.resolution_x, "resolution_y": render.resolution_y,
            "resolution_percentage": render.resolution_percentage,
            "pixel_aspect_x": round(render.pixel_aspect_x, 6), "pixel_aspect_y": round(render.pixel_aspect_y, 6),
        },
        # World matrix of the camera at every position: covers the sphere's camera positions,
        # the Track-To constraint and the position of the character it points at.
        "camera_matrices": [_rounded(v for row in view.matrix_world for v in row) for view in ctx.cameras],
        "meshes": {o.name: {"geometry": _mesh_geometry_hash(o),
                            "matrix_world": _rounded(v for row in o.matrix_world for v in row)}
                   for o in meshes},
    }


def inspect_scene(config):
    """Validates the scene for config and describes it (scene_info). Returns (ctx, scene_info);
    the scene is left as it was (camera location, neutral pose)."""
    ctx = prepare(config)
    try:
        precompute_cameras(ctx)
        return ctx, scene_info(ctx)
    finally:
        _restore_scene(ctx)


def _check_eyes_move(ctx, rows_by_camera):
    """
    Fails if the eyes did not follow the eye controller in the first unit computed: the gaze
    samples of a unit are different controller positions, so the gaze direction must change.
    Catches a character_dna rig instance that is not initialized (e.g. DNA files missing),
    which would otherwise silently produce a dataset with the eyes always looking the same way.
    """
    if ctx.rig_inst is not None and not getattr(ctx.rig_inst, "head_initialized", True):
        raise RuntimeError(f"[Gaze Dataset Creator] character_dna did not initialize rig instance "
                           f"'{ctx.rig_inst.name}' (are its DNA files readable?): the eyes cannot move.")
    rows = rows_by_camera[0]
    if len(rows) > 1 and ctx.config.larghezza > 0 and len({tuple(row[0:3]) for row in rows}) == 1:
        raise RuntimeError(
            "[Gaze Dataset Creator] The eyes do not move: every gaze sample of the first unit has the same gaze "
            "direction. For MetaHuman characters, check that character_dna is enabled and the rig instance's DNA "
            "files exist; for MB-Lab, check the eye controller bone.")


def run_units(ctx, units, on_unit_done, should_stop=None, expected_scene=None):
    """
    Computes the given work units ((head_idx, gaze_row) pairs) and passes each result to
    on_unit_done(unit, rows_by_camera, seconds). Checks should_stop() before every unit.
    If expected_scene (a scene_info() dict, e.g. from the run manifest) is given, fails
    before computing anything when the current scene differs from it.
    Returns True if every unit was computed, False if stopped early. The scene is restored
    (neutral pose, camera location, character_dna auto-evaluation) also on errors.
    """
    try:
        # Disable character_dna's automatic depsgraph-listener evaluation for the
        # duration of generation. With the armature in Pose Mode, that listener would
        # otherwise re-run a full RigLogic solve on every view_layer.update() in addition
        # to our own explicit evaluate() call — doubling DNA evaluation cost for
        # work we already trigger ourselves. Restored in _restore_scene.
        if ctx.rig_inst is not None:
            ctx.rig_inst.auto_evaluate = False

        precompute_cameras(ctx)
        if expected_scene is not None:
            # JSON round trip: compare exactly what would be written to a manifest
            current = json.loads(json.dumps(scene_info(ctx)))
            if current != expected_scene:
                import runstore
                diffs = runstore.describe_scene_differences(expected_scene, current)
                raise RuntimeError("The scene does not match the run (was the .blend file modified after the "
                                   "run was created?). Differences (run -> current scene):\n  " + "\n  ".join(diffs))
        # Fetch the depsgraph once: bpy.context.evaluated_depsgraph_get() is expensive
        # (~3ms/call, measured). The handle stays valid and reflects the latest state as
        # long as view_layer.update() runs before each read (which _evaluate_pose does).
        ctx.depsgraph = bpy.context.evaluated_depsgraph_get()

        checked = False
        for unit in units:
            if should_stop is not None and should_stop():
                return False
            t0 = time.perf_counter()
            rows_by_camera = process_unit(ctx, *unit)
            if not checked:
                _check_eyes_move(ctx, rows_by_camera)
                checked = True
            on_unit_done(unit, rows_by_camera, time.perf_counter() - t0)
        return True
    finally:
        _restore_scene(ctx)


def create_run(ctx, scene, results_dir):
    """Creates the run folder (see runstore.py) for an inspected scene (inspect_scene) and returns its path."""
    import runstore
    from dataclasses import asdict
    run_dir = runstore.create_run(
        results_dir,
        asdict(ctx.config),
        scene,
        build_header(ctx),
        n_cameras=len(ctx.camera_positions),
        n_heads=len(ctx.head_positions),
        blend_file=bpy.data.filepath,
    )
    print(f"[Gaze Dataset Creator] New run: {run_dir}")
    return run_dir


def save_scene_snapshot(run_dir):
    """
    Saves a copy of the current scene in the run folder: the worker processes load it from
    disk, so the user's .blend file does not need to be saved (and is left untouched: same
    path, unsaved changes kept). Relative paths are remapped to stay valid from the run folder.
    """
    import runstore
    path = runstore.snapshot_path(run_dir)
    # relative_remap fixes Blender's own paths (images, libraries...) but not the DNA file paths
    # of character_dna: a //relative path would point inside the run folder. Write them as
    # absolute paths in the copy, then restore the user's values.
    original = []
    for rig_inst in character_dna_rig_instances():
        for attr in ("head_dna_file_path", "body_dna_file_path"):
            value = getattr(rig_inst, attr)
            if value.startswith("//"):
                original.append((rig_inst, attr, value))
                setattr(rig_inst, attr, bpy.path.abspath(value))
    try:
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, relative_remap=True)
    finally:
        for rig_inst, attr, value in original:
            setattr(rig_inst, attr, value)
    return path


def generate_dataset(config, results_dir=None):
    """Generates the whole dataset inside this Blender process. Returns the run folder;
    the CSV is <run folder>/dataset_gaze.csv."""
    import runstore
    if results_dir is None:
        results_dir = default_results_dir()
    print(f"[Gaze Dataset Creator] Seed: {config.seed}")

    ctx, scene = inspect_scene(config)
    run_dir = create_run(ctx, scene, results_dir)
    ctx.png_dir = runstore.png_dir(run_dir)
    manifest = runstore.load_manifest(run_dir)
    units = runstore.all_units(manifest)
    n_cameras = manifest["n_cameras"]
    print(f"\nStep 4: Starting dataset generation... {manifest['n_heads']} head poses x "
          f"{config.cols * config.rows} gaze samples x {n_cameras} cameras = "
          f"{len(units) * config.cols * n_cameras} rows, in {len(units)} units.")

    t_start = time.perf_counter()
    head_seconds = 0.0

    def on_unit_done(unit, rows_by_camera, seconds):
        nonlocal head_seconds
        runstore.write_unit(run_dir, unit, rows_by_camera)
        head_seconds += seconds
        head_idx, gaze_row = unit
        if gaze_row == config.rows - 1:
            done = runstore.count_done_units(run_dir)
            print(f"  Head pose {head_idx + 1}/{manifest['n_heads']} ({n_cameras} cameras) processed in "
                  f"{head_seconds:.2f}s. Progress: {done / len(units) * 100:.1f}%")
            head_seconds = 0.0

    run_units(ctx, units, on_unit_done)
    output_csv_path = runstore.merge(run_dir)
    print(f"\n Dataset generation complete in {time.perf_counter() - t_start:.1f}s! Data saved to: {output_csv_path}")
    return run_dir
