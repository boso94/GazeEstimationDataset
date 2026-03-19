import bpy
import mathutils
import bpy_extras
import csv
import os
import time
from mathutils import Vector, Quaternion
import random
from math import radians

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

def generate_dataset(character_name, mediapipe_indices_list, eye_left_idx, eye_right_idx, character_rig, controller, head_bone_name, larghezza, altezza, USE_TESTING, colonne, righe, PRE_POSE,gaze_uniform_sampling):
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

    head_armature = bpy.data.objects.get(character_rig)
    if not head_armature:
        raise NameError(f"Head armature '{character_rig}' not found.")

    sfera = bpy.data.objects.get(camera_positions_object)
    if not sfera:
        raise NameError(f"Sphere '{camera_positions_object}' for camera positions not found.")
    print("...all objects found.")

    # --- 2. SETUP POSE MODE and BONES ---
    print("Step 2: Setting up pose mode and bones...")
    bpy.context.view_layer.objects.active = armatureController
    if bpy.context.object.mode != 'POSE':
        bpy.ops.object.mode_set(mode='POSE')

    poseController = armatureController.pose.bones.get(controller)
    if not poseController:
        raise NameError(f"Pose bone '{controller}' not found in armature '{character_rig}'.")
    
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

    # Create a dictionary for easy lookup of MediaPipe index from a Blender index.
    landmark_map = dict(zip(landmark_indices_base, mediapipe_indices_list))
    
                             
    right_eye_center_indices_base = collect_group_indices(obj, group_right)
    left_eye_center_indices_base = collect_group_indices(obj, group_left)
    print("...pre-calculation complete.")

    # --- 4. GENERATE DATA AND WRITE TO CSV ---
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
                bpy.context.view_layer.update()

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

                for i, (x, y, z) in enumerate(positionsEye):
                    poseController.location = (x, y, z)
                    bpy.context.view_layer.update()

                    if RENDER and not PRE_POSE:
                        bpy.context.scene.render.filepath = bpy.path.abspath(blend_path + f"/PNG/head{head_idx}_pose{i}.png")
                        bpy.ops.render.render(write_still=True)

                    depsgraph = bpy.context.evaluated_depsgraph_get()
                    obj_eval = obj.evaluated_get(depsgraph)
                    mesh_eval = obj_eval.data

                    # Calculate gaze vector in camera space
                    right_eye_pupil = obj_eval.matrix_world @ mesh_eval.vertices[eye_right_idx].co
                    left_eye_pupil = obj_eval.matrix_world @ mesh_eval.vertices[eye_left_idx].co
                    right_eye_center = compute_group_center_world(obj_eval, mesh_eval, right_eye_center_indices_base)
                    left_eye_center = compute_group_center_world(obj_eval, mesh_eval, left_eye_center_indices_base)

                    right_gaze_vector = (right_eye_pupil - right_eye_center).normalized() if right_eye_center else Vector(
                        (0, 0, 1))
                    left_gaze_vector = (left_eye_pupil - left_eye_center).normalized() if left_eye_center else Vector(
                        (0, 0, 1))
                    average_gaze_vector = ((right_gaze_vector + left_gaze_vector) * 0.5).normalized()
                    gaze_cam_space = (camera.matrix_world.inverted().to_3x3() @ average_gaze_vector).normalized()

                    # Get head pose
                    head_quat, head_mat, head_tvec = get_head_pose_relative_to_camera(camera, head_armature, head_bone_name)

                    # Project landmarks to 2D
                    render = scene.render
                    width = render.resolution_x * render.resolution_percentage / 100
                    height = render.resolution_y * render.resolution_percentage / 100

                    # --- Get camera intrinsic matrix K ---
                    K = camera.calc_matrix_camera(depsgraph, x=render.resolution_x, y=render.resolution_y, scale_x=render.pixel_aspect_x, scale_y=render.pixel_aspect_y)
                    fx = K[0][0]
                    fy = K[1][1]
                    cx = K[0][2]
                    cy = K[1][2]

                    landmark_data = []
                    for vi in landmark_indices_base:
                        world_coord = obj_eval.matrix_world @ mesh_eval.vertices[vi].co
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


# --- RUN SCRIPT ---
if __name__ == "__main__":
    try:
        generate_dataset()
    except (NameError, ValueError, Exception) as e:
        print(f"\n SCRIPT FAILED: {e}")
        # We might re-raise the error here