import bpy
import mathutils
import bpy_extras
import csv
import os
import time
from mathutils import Vector, Quaternion
import random
from math import radians
from intrinsic_matrix import get_calibration_matrix_K

# --- CONFIGURATION ---
# Set to True to use the MATRIX representation for head pose, False for Quaternions.
# MATRIX representation is often better for neural networks.
USE_MAT_REPRESENTATION = True

# Set true to run a test analysis, False for a complete analysis
#USE_TESTING = True

# Set True to render the images, False otherwise
RENDER = False

blend_path = "//Results"
if os.path.exists(bpy.path.abspath(blend_path)) != True:
    os.mkdir(bpy.path.abspath(blend_path))
    os.mkdir(bpy.path.abspath(blend_path + "/CSV"))
    os.mkdir(bpy.path.abspath(blend_path + "/PNG"))
output_csv_path = bpy.path.abspath(blend_path + "/CSV/dataset_gaze.csv")

# --- VARIABILI --- 

# Nome del vertex group dell'occhio destro
group_right = "InternoOcchioDestro"
# Nome del vertex group dell'occhio sinistro
group_left = "InternoOcchioSinistro"
# Nome del vertex group di cui eseguire il tracking
landmark_group_name = "LandmarksCompleto"
# Nome dell'oggetto che contiene le posizioni delle camere
camera_positions_object = "SferaCamere"
# Max amount di randomness per lo sguardo
maxGazeRand = 0.0
# Max amount di randomness per la testa
maxHeadRand = 0.0

# --- DATI RELATIVI A YAW E PITCH ---

yaw_range = 90.0
pitch_range = 90.0

yaw_cols = 2
pitch_cols = 2

# --- FINE ---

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


def get_head_pose_relative_to_camera(camera, armature, bone_name):
    """
    Calculates the head's rotation relative to the camera.
    Returns both the normalized quaternion and the 9D representation.
    """
    bone = armature.pose.bones.get(bone_name)
    if not bone:
        # This check is now also done at the start of the script
        return None, None, None

    # Calculate the bone's transformation matrix in camera space
    bone_world_matrix = armature.matrix_world @ bone.matrix
    bone_in_camera_space = camera.matrix_world.inverted() @ bone_world_matrix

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

def get_vertex_group_indexes(character, landmark_group):
    
    umano = bpy.data.objects.get(character)
    vg = umano.vertex_groups[landmark_group]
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
    
def moveRandom(coord, ceil):
    range = random.uniform(-ceil,ceil)
    return coord * (1 + range)

# --- MAIN SCRIPT LOGIC ---

def generate_dataset(character_name, mediapipe_indices_list, eye_left_idx, eye_right_idx, character_rig, controller, head_bone_name, larghezza, altezza, USE_TESTING, colonne, righe, PRE_POSE, gaze_uniform_sampling, body_rig=None, eye_right_object=None, eye_left_object=None):
    """Main function to generate the entire dataset."""
    scene = bpy.context.scene
    camera = scene.camera
    
    if USE_TESTING:
        cols = colonne
        rows = righe
        camera_positions_group = "FixedCamera"
    else:
        camera_positions_group = "PosizioniCamera"
        cols = colonne
        rows = righe 

    # --- 1. GET BLENDER OBJECTS (with safety checks) ---
    print("Step 1: Verifying objects in the scene...")
    obj = bpy.data.objects.get(character_name)
    if not obj:
        raise NameError(
            f"Character mesh '{character_name}' not found. Please check the name in the CONFIGURATION section.")
            
    armatureController = bpy.data.objects.get(character_rig)
    if not armatureController:
        raise NameError(f"Controller armature '{character_rig}' not found.")

    head_armature_name = body_rig if body_rig is not None else character_rig
    head_armature = bpy.data.objects.get(head_armature_name)
    if not head_armature:
        raise NameError(f"Head armature '{head_armature_name}' not found.")

    obj_eye_right = bpy.data.objects.get(eye_right_object) if eye_right_object else None
    obj_eye_left  = bpy.data.objects.get(eye_left_object)  if eye_left_object  else None
    if eye_right_object and not obj_eye_right:
        raise NameError(f"Eye right mesh '{eye_right_object}' not found.")
    if eye_left_object and not obj_eye_left:
        raise NameError(f"Eye left mesh '{eye_left_object}' not found.")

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

    poseController = armatureController.pose.bones.get(controller)
    if not poseController:
        raise NameError(f"Pose bone '{controller}' not found in armature '{character_rig}'.")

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
    try:
        import importlib
        # Find character_dna regardless of which repository it is installed from
        # (e.g. bl_ext.user_default.character_dna or bl_ext.polyhammer.character_dna_pro).
        _dna_candidates = [
            a.module for a in bpy.context.preferences.addons
            if 'character_dna' in a.module.lower()
        ]
        _dna_mod = None
        for _candidate in _dna_candidates:
            try:
                _dna_mod = importlib.import_module(_candidate)
                break
            except ImportError:
                continue
        if _dna_mod is not None:
            _ToolInfo = importlib.import_module(_dna_mod.__name__ + ".constants").ToolInfo
            _dna_utils = importlib.import_module(_dna_mod.__name__ + ".utilities")
            _scene_props = getattr(bpy.context.scene, _ToolInfo.NAME, None)
            if _scene_props:
                for _ri in _scene_props.rig_instance_list:
                    if _ri.face_board and _ri.face_board.name == character_rig:
                        rig_inst = _ri
                        break
            if rig_inst is not None:
                _dna_wm_props = _dna_utils.get_addon_window_manager_properties()
    except Exception:
        pass

    # For MetaHuman characters, rig_inst is mandatory: without it CTRL_C_eye changes
    # never reach the mesh and the entire dataset is silently generated with fixed eyes.
    # Fail loudly here rather than producing quietly wrong data.
    # If this fires, open the face_gui in the viewport (select it, enter Pose Mode)
    # to force character_dna to register the rig instance, then retry.
    is_metahuman = character_name.endswith("_head_lod0_mesh")
    if is_metahuman and rig_inst is None:
        raise RuntimeError(
            f"[Gaze Dataset Creator] character_dna rig instance not found for '{character_rig}'.\n"
            f"  character_dna is not installed/enabled, or has not yet registered this rig.\n"
            f"  Fix: select '{character_rig}' in the viewport, enter Pose Mode once, "
            f"then press Generate Dataset again."
        )
    if rig_inst is not None:
        print(f"[Gaze Dataset Creator] character_dna rig instance found: OK")
        # Disable character_dna's automatic depsgraph-listener evaluation for the
        # duration of generation. With the armature in Pose Mode, that listener would
        # otherwise re-run a full RigLogic solve on every view_layer.update() in addition
        # to our own explicit evaluate() call below — doubling DNA evaluation cost for
        # work we already trigger ourselves. Restored to True once generation finishes.
        rig_inst.auto_evaluate = False
    else:
        print(f"[Gaze Dataset Creator] character_dna not present, skipping DNA evaluation (MB Lab mode)")

    headController = head_armature.pose.bones.get(head_bone_name)
    
    if not head_armature.pose.bones.get(head_bone_name):
        raise NameError(f"Head bone '{head_bone_name}' not found in armature '{character_rig}'.")
    print("...setup complete.")

    # --- 3. PRE-CALCULATE DATA --- # BLOCCO INSERITO ALL'INTERNO DEL LOOP
    #print("Step 3: Pre-calculating indices and positions...")
    # Calculate grid of eye positions
    #x_min, y_min = -larghezza / 2, -altezza / 2
    #x_step = larghezza / (cols - 1) if cols > 1 else 0
    #y_step = altezza / (rows - 1) if rows > 1 else 0
    #positionsEye = [(moveRandom(x_min + col * x_step, maxGazeRand), moveRandom(y_min + row * y_step, maxGazeRand), 0) for row in range(rows) for col in range(cols)]
    
    # --- CALCOLO ROTAZIONI TESTA
    # Calculate grid of head positions
    #yaw_min, pitch_min = -yaw_range / 2, -pitch_range / 2
    #yaw_step = yaw_range / (yaw_cols - 1) if yaw_cols > 1 else 0
    #pitch_step = pitch_range / (pitch_cols - 1) if pitch_cols > 1 else 0
    #positionsHead = [(moveRandom(yaw_min + yaw_col * yaw_step, maxHeadRand), moveRandom(pitch_min + pitch_col * pitch_step, maxHeadRand), 0) for yaw_col in range(yaw_cols) for pitch_col in range (pitch_cols)]
    
    # --- FINE ---
    
    # Get camera positions from the sphere's vertex group
    group_idx = sfera.vertex_groups[camera_positions_group].index
    vertici_gruppo = [(v.index, sfera.matrix_world @ v.co) for v in sfera.data.vertices if
                      any(g.group == group_idx for g in v.groups)]
    if not vertici_gruppo:
        raise ValueError(
            f"No vertices found in group '{camera_positions_group}' on sphere '{camera_positions_object}'.")
    
    landmark_indices_base = get_vertex_group_indexes(character_name, landmark_group_name)

    # Pupil landmark indices from eye meshes (empty for MB Lab)
    if obj_eye_right and obj_eye_left:
        pupil_right_indices_base = get_vertex_group_indexes(eye_right_object, "PupillaDestra")
        pupil_left_indices_base  = get_vertex_group_indexes(eye_left_object,  "PupillaSinistra")
    else:
        pupil_right_indices_base = []
        pupil_left_indices_base  = []

    # Split mediapipe indices: face first, then right pupil, then left pupil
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
    print("...pre-calculation complete.")

    # --- 4. GENERATE DATA AND WRITE TO CSV ---
    # Fetch the depsgraph once: bpy.context.evaluated_depsgraph_get() is expensive
    # (~3ms/call, measured) and re-fetching it for every one of the 1M+ gaze samples
    # was pure overhead. The handle stays valid and reflects the latest state as long
    # as view_layer.update() runs before each read (which the loop below already does).
    depsgraph = bpy.context.evaluated_depsgraph_get()

    # Camera intrinsics only depend on lens/sensor/resolution, never on camera
    # position, head pose, or gaze — constant for the whole run, so compute once
    # instead of on every one of the 1M+ gaze samples.
    render = scene.render
    width = render.resolution_x * render.resolution_percentage / 100
    height = render.resolution_y * render.resolution_percentage / 100
    fx, fy, cx, cy, skew = get_calibration_matrix_K(camera)

    # Calculate total poses based on gaze samples * head poses
    total_gaze_samples = cols * rows
    total_head_positions = yaw_cols*pitch_cols
    total_poses = total_head_positions * total_gaze_samples * len(vertici_gruppo)
    processed_poses = 0
    print(f"\nStep 4: Starting dataset generation... Total poses to process: {total_poses}")

    # Use 'with' statement for safe file handling. It ensures the file is
    # always closed properly, even if an error occurs.
    file_needs_header = not os.path.exists(output_csv_path) or os.path.getsize(output_csv_path) == 0
    with open(output_csv_path, mode='a', newline='') as file:
        writer = csv.writer(file, delimiter=';')
        header_written = not file_needs_header
        

        for cam_idx, (v_idx, cam_position) in enumerate(vertici_gruppo):
            camera.location = cam_position
        
            # --- AGGIUNTO CICLO FOR TESTA ---
            # Calculate grid of head positions for this camera position
            yaw_min, pitch_min = -yaw_range / 2, -pitch_range / 2
            yaw_step = yaw_range / (yaw_cols - 1) if yaw_cols > 1 else 0
            pitch_step = pitch_range / (pitch_cols - 1) if pitch_cols > 1 else 0
            positionsHead = [(moveRandom(yaw_min + yaw_col * yaw_step, maxHeadRand),
                              moveRandom(pitch_min + pitch_col * pitch_step, maxHeadRand), 0) for yaw_col in range(yaw_cols)
                             for pitch_col in range(pitch_cols)]
            for head_idx, (yaw, pitch, roll) in enumerate(positionsHead):
                headController.rotation_mode = 'XYZ'
                headController.rotation_euler = (radians(pitch), radians(yaw), radians(roll))
                # No update here: let the single update inside the eye loop cover both

                x_min, y_min = -larghezza / 2, -altezza / 2
                if gaze_uniform_sampling:
                    # NEW LOGIC: Uniform random sampling
                    # We use cols * rows as the total number of random samples to generate.
                    positionsEye = []

                    for _ in range(total_gaze_samples):
                        random_x = random.uniform(x_min, x_min + larghezza)  # Range is [-larghezza/2, larghezza/2]
                        random_y = random.uniform(y_min, y_min + altezza)  # Range is [-altezza/2, altezza/2]
                        positionsEye.append((random_x, random_y, 0))
                else:
                    # DEFAULT LOGIC: Grid-based sampling with randomness
                    x_step = larghezza / (cols - 1) if cols > 1 else 0
                    y_step = altezza / (rows - 1) if rows > 1 else 0
                    positionsEye = [(moveRandom(x_min + col * x_step, maxGazeRand), moveRandom(y_min + row * y_step, maxGazeRand), 0) for row in range(rows) for col in range(cols)]

            # --- FINE ---

            # SE SI TOGLIE IL CICLO FOR DELLA TESTA, DA QUI...

                if RENDER and PRE_POSE:
                    bpy.context.scene.render.filepath = bpy.path.abspath(blend_path + f"/PNG/cam{cam_idx}_head{head_idx}.png")
                    bpy.ops.render.render(write_still=True)

                t0 = time.perf_counter()
                buffer = []
                # Head pose relative to the camera only depends on head_idx/cam_idx,
                # not on gaze — computed once per head pose instead of once per gaze
                # sample (previously recomputed 24x18=432 times with the identical result).
                head_quat = head_mat = head_tvec = None

                for i, (x, y, z) in enumerate(positionsEye):
                    poseController.location = (x, y, z)
                    bpy.context.view_layer.update()
                    if rig_inst is not None:
                        # MetaHuman: trigger character_dna evaluation so the mesh
                        # (eyeballs, eyelids, expressions) actually follows CTRL_C_eye.
                        # Without this call the depsgraph_update_post handler is bypassed.
                        #
                        # character_dna's post_render handler sets evaluate_dependency_graph=False
                        # and schedules a timer to restore it.  That timer never fires during
                        # our loop, so every evaluate() after the first render would be a no-op.
                        # Force the flag back to True so our call is never silently skipped.
                        if _dna_wm_props is not None and not _dna_wm_props.evaluate_dependency_graph:
                            _dna_wm_props.evaluate_dependency_graph = True
                        rig_inst.evaluate(component="head")
                        # evaluate() writes new bone/shape-key values but does not itself
                        # propagate them into the evaluated mesh: reading obj_eval.data right
                        # after would still return the PREVIOUS sample's mesh (verified: a
                        # one-sample lag). A second, cheap view_layer.update() — not another
                        # full evaluate() — is enough to make the read below reflect this sample.
                        bpy.context.view_layer.update()

                    if RENDER and not PRE_POSE:
                        bpy.context.scene.render.filepath = bpy.path.abspath(blend_path + f"/PNG/cam{cam_idx}_head{head_idx}_pose{i}.png")
                        bpy.ops.render.render(write_still=True)

                    obj_eval = obj.evaluated_get(depsgraph)
                    mesh_eval = obj_eval.data

                    if obj_eye_right and obj_eye_left:
                        obj_eye_right_eval = obj_eye_right.evaluated_get(depsgraph)
                        mesh_eye_right_eval = obj_eye_right_eval.data
                        obj_eye_left_eval = obj_eye_left.evaluated_get(depsgraph)
                        mesh_eye_left_eval = obj_eye_left_eval.data
                    else:
                        obj_eye_right_eval = obj_eval
                        mesh_eye_right_eval = mesh_eval
                        obj_eye_left_eval = obj_eval
                        mesh_eye_left_eval = mesh_eval

                    # Calculate gaze vector in camera space
                    right_eye_pupil = obj_eye_right_eval.matrix_world @ mesh_eye_right_eval.vertices[eye_right_idx].co
                    left_eye_pupil = obj_eye_left_eval.matrix_world @ mesh_eye_left_eval.vertices[eye_left_idx].co
                    right_eye_center = compute_group_center_world(obj_eye_right_eval, mesh_eye_right_eval, right_eye_center_indices_base)
                    left_eye_center = compute_group_center_world(obj_eye_left_eval, mesh_eye_left_eval, left_eye_center_indices_base)

                    right_gaze_vector = (right_eye_pupil - right_eye_center).normalized() if right_eye_center else Vector(
                        (0, 0, 1))
                    left_gaze_vector = (left_eye_pupil - left_eye_center).normalized() if left_eye_center else Vector(
                        (0, 0, 1))
                    average_gaze_vector = ((right_gaze_vector + left_gaze_vector) * 0.5).normalized()
                    gaze_cam_space = (camera.matrix_world.inverted().to_3x3() @ average_gaze_vector).normalized()

                    # Get head pose (once per head pose, see head_quat init above)
                    if head_quat is None:
                        head_quat, head_mat, head_tvec = get_head_pose_relative_to_camera(camera, head_armature, head_bone_name)

                    # Project landmarks to 2D
                    landmark_data = []
                    for vi in landmark_indices_base:
                        world_coord = obj_eval.matrix_world @ mesh_eval.vertices[vi].co
                        projected = bpy_extras.object_utils.world_to_camera_view(scene, camera, world_coord)
                        pixel_x = projected.x * width
                        pixel_y = (1 - projected.y) * height
                        landmark_data.append([vi, pixel_x, pixel_y])
                    for vi in pupil_right_indices_base:
                        world_coord = obj_eye_right_eval.matrix_world @ mesh_eye_right_eval.vertices[vi].co
                        projected = bpy_extras.object_utils.world_to_camera_view(scene, camera, world_coord)
                        pixel_x = projected.x * width
                        pixel_y = (1 - projected.y) * height
                        landmark_data.append([vi, pixel_x, pixel_y])
                    for vi in pupil_left_indices_base:
                        world_coord = obj_eye_left_eval.matrix_world @ mesh_eye_left_eval.vertices[vi].co
                        projected = bpy_extras.object_utils.world_to_camera_view(scene, camera, world_coord)
                        pixel_x = projected.x * width
                        pixel_y = (1 - projected.y) * height
                        landmark_data.append([vi, pixel_x, pixel_y])

                    # Build the data row for the CSV
                    data_row = [f"{gaze_cam_space.x:.6f}", f"{gaze_cam_space.y:.6f}", f"{gaze_cam_space.z:.6f}"]

                    if head_tvec:  # Add translation vector to data row
                        data_row.extend([f"{head_tvec.x:.6f}", f"{head_tvec.y:.6f}", f"{head_tvec.z:.6f}"])
                    else:
                        data_row.extend(["0.0", "0.0", "0.0"])  # We add placeholders if tvec is None

                    # Add camera intrinsics to data row
                    data_row.extend([f"{width}", f"{height}", f"{fx:.6f}", f"{fy:.6f}", f"{cx:.6f}", f"{cy:.6f}"])

                    if USE_MAT_REPRESENTATION:
                        data_row.extend([f"{val:.6f}" for val in head_mat])
                    else:
                        data_row.extend(
                            [f"{head_quat.w:.6f}", f"{head_quat.x:.6f}", f"{head_quat.y:.6f}", f"{head_quat.z:.6f}"])

                    for lm_row in landmark_data:
                        data_row.extend([f"{lm_row[1]:.3f}", f"{lm_row[2]:.3f}"])

                    if not header_written:
                        headers = ['gaze_x', 'gaze_y', 'gaze_z','head_tvec_x', 'head_tvec_y', 'head_tvec_z', 'width', 'height', 'fx', 'fy', 'cx', 'cy']
                        if USE_MAT_REPRESENTATION:
                            headers.extend([f'head_mat_{i}' for i in range(1, 10)])
                        else:
                            headers.extend(['head_qw', 'head_qx', 'head_qy', 'head_qz'])
                        for blender_idx in landmark_indices_base:
                            mediapipe_idx = landmark_map[blender_idx]
                            headers.extend([f"{mediapipe_idx}_x", f"{mediapipe_idx}_y"])
                        for blender_idx in pupil_right_indices_base:
                            mediapipe_idx = pupil_right_map[blender_idx]
                            headers.extend([f"{mediapipe_idx}_x", f"{mediapipe_idx}_y"])
                        for blender_idx in pupil_left_indices_base:
                            mediapipe_idx = pupil_left_map[blender_idx]
                            headers.extend([f"{mediapipe_idx}_x", f"{mediapipe_idx}_y"])
                        writer.writerow(headers)
                        header_written = True

                    buffer.append(data_row)
                    processed_poses += 1

                writer.writerows(buffer)
                t1 = time.perf_counter()
                progress = (processed_poses / total_poses) * 100
                print(f"  Camera: {cam_idx + 1}/{len(vertici_gruppo)}: head pose {head_idx + 1}/{total_head_positions} processed in {t1 - t0:.2f}s. Camera {cam_idx} progress: {progress:.1f}%")
                # ...FINO A QUI VA TUTTO INDENTATO INDIETRO

    print(f"\n Dataset generation complete! Data saved to: {output_csv_path}")

    # Restore character_dna's automatic evaluation so the rig responds normally to
    # interactive posing in the viewport again.
    if rig_inst is not None:
        rig_inst.auto_evaluate = True

    # --- CLEANUP: reset rig to neutral pose ---
    # After generation the CTRL_C_eye and head bone are left at the last sampled position
    # (typically an extreme corner / rotation). This causes the character to look wrong in
    # the viewport after the run. Reset everything and re-evaluate so the scene is tidy.
    try:
        poseController.location = (0.0, 0.0, 0.0)
        headController.rotation_mode = 'XYZ'
        headController.rotation_euler = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()
        if rig_inst is not None:
            if _dna_wm_props is not None:
                _dna_wm_props.evaluate_dependency_graph = True
                _dna_wm_props.is_rendering = False
            rig_inst.evaluate(component="head")
        print("[Gaze Dataset Creator] Rig reset to neutral pose.")
    except Exception as _cleanup_err:
        print(f"[Gaze Dataset Creator] Cleanup warning: {_cleanup_err}")


# --- RUN SCRIPT ---
if __name__ == "__main__":
    try:
        generate_dataset()
    except (NameError, ValueError, Exception) as e:
        print(f"\n SCRIPT FAILED: {e}")
        # We might re-raise the error here