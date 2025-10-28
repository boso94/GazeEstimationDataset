import bpy
import mathutils
import bpy_extras
import csv
import os
import time
from mathutils import Vector, Quaternion

# --- CONFIGURATION ---
# Set to True to use the 6D representation for head pose, False for Quaternions.
# 6D is often better for neural networks.
USE_6D_REPRESENTATION = True

# Set true to run a test analysis, False for a complete analysis
USE_TESTING = True

# Set True to render the images, False otherwise
RENDER = False

blend_path = "//Results"
if os.path.exists(bpy.path.abspath(blend_path)) != True:
    os.mkdir(bpy.path.abspath(blend_path))
    os.mkdir(bpy.path.abspath(blend_path + "/CSV"))
    os.mkdir(bpy.path.abspath(blend_path + "/PNG"))
output_csv_path = bpy.path.abspath(blend_path + "/CSV/dataset_gaze.csv")

# --- VARIABILI --- 

# Nome della mesh del manichino
character_name = "mb_male"
# Nome del rig del manichino
character_rig = character_name + "_rig"
# Nome del bone degli occhi
controller = "eyes" 
# Nome del bone della testa
head_bone_name = "head"
# Nome del vertex group dell'occhio destro
group_right = "InternoOcchioDestro"
# Nome del vertex group dell'occhio sinistro
group_left = "InternoOcchioSinistro"
# Nome del vertex group di cui eseguire il tracking
landmark_group_name = "LandmarksCompleto"
'''
# Vertice del centro dell'occhio sinistro
eye_left_idx = 1214
# Vertice del centro dell'occhio sinistro
eye_right_idx = 7166
'''
# Span in larghezza del movimento dello sguardo
larghezza = 0.27898
# Span in altezza del movimento dello sguardo
altezza = 0.2003
# Nome dell'oggetto contiene le posizioni delle camere
camera_positions_object = "SferaCamere"

if USE_TESTING:
    cols = 2
    rows = 2
    camera_positions_group = "PosizioniCameraTest"
else:
    camera_positions_group = "PosizioniCamera"
    cols = 24
    rows = 18 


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
    Returns both the normalized quaternion and the 6D representation.
    """
    bone = armature.pose.bones.get(bone_name)
    if not bone:
        # This check is now also done at the start of the script
        return None, None

    # Calculate the bone's transformation matrix in camera space
    bone_world_matrix = armature.matrix_world @ bone.matrix
    bone_in_camera_space = camera.matrix_world.inverted() @ bone_world_matrix

    # --- Extract Quaternion ---
    q = bone_in_camera_space.to_quaternion()
    # Normalize and enforce sign convention to avoid ambiguity (q == -q)
    if q.w < 0:
        q = -q

    # --- Extract 6D Representation ---
    # The 6D representation is the first two columns of the rotation matrix
    rot_matrix = bone_in_camera_space.to_3x3()
    representation_6d = list(rot_matrix.col[0]) + list(rot_matrix.col[1])

    return q, representation_6d

def get_vertex_group_indexes(character, landmark_group):
    
    umano = bpy.data.objects.get(character)
    vg = umano.vertex_groups[landmark_group]
    landmark_indices = []
    
    for v in umano.data.vertices:
        for g in v.groups:
            if g.group == vg.index:
                landmark_indices.append(v.index)
    
    return landmark_indices


# --- MAIN SCRIPT LOGIC ---

def generate_dataset():
    """Main function to generate the entire dataset."""
    scene = bpy.context.scene
    camera = scene.camera

    # --- 1. GET BLENDER OBJECTS (with safety checks) ---
    print("Step 1: Verifying objects in the scene...")
    obj = bpy.data.objects.get(character_name)
    if not obj:
        raise NameError(
            f"Character mesh '{character_name}' not found. Please check the name in the CONFIGURATION section.")
            
    match character_name:
        case "mb_male":
            eye_left_idx = 1214
            eye_right_idx = 7166
            mediapipe_indices_list = [473, 476, 477, 474, 475, 384, 362, 
            450, 463, 398, 414, 453, 257, 445, 336, 467, 291, 339, 452, 
            255, 432, 386, 388, 385, 380, 374, 373, 390, 381, 249, 261, 
            300, 342, 327, 460, 454, 468, 469, 472, 471, 470, 168, 6, 1, 
            0, 17, 152, 157, 133, 230, 243, 173, 190, 233, 27, 225, 107, 
            247, 61, 110, 232, 25, 212, 159, 161, 158, 153, 145, 144, 163, 
            154, 7, 31, 70, 113, 98, 240, 234, 466, 263, 387, 382, 246, 33, 
            160, 155]
            print(f'Male MediaPipe = {mediapipe_indices_list}')
        case "mb_female":
            eye_left_idx = 593
            eye_right_idx = 6941
            # Lista di indici MediaPipe tracciati
            mediapipe_indices_list = [473, 476, 477, 474, 475, 387, 
            386, 466, 263, 362, 450, 467, 463, 398, 414, 453, 257, 
            445, 336, 291, 300, 339, 452, 255, 432, 342, 261, 327, 
            460, 454, 468, 469, 472, 471, 470, 168, 6, 1, 0, 17, 
            152, 160, 159, 246, 33, 133, 230, 247, 243, 173, 190, 
            233, 27, 225, 107, 61, 70, 110, 232, 25, 212, 113, 31, 
            98, 240, 234, 388, 385, 373, 390, 249, 381, 382, 380, 
            384, 374, 161, 158, 144, 163, 7, 154, 155, 153, 157, 145]
            print(f'Female MediaPipe = {mediapipe_indices_list}')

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

    if not head_armature.pose.bones.get(head_bone_name):
        raise NameError(f"Head bone '{head_bone_name}' not found in armature '{character_rig}'.")
    print("...setup complete.")

    # --- 3. PRE-CALCULATE DATA ---
    print("Step 3: Pre-calculating indices and positions...")
    # Calculate grid of eye positions
    x_min, y_min = -larghezza / 2, -altezza / 2
    x_step = larghezza / (cols - 1) if cols > 1 else 0
    y_step = altezza / (rows - 1) if rows > 1 else 0
    positionsEye = [(x_min + col * x_step, y_min + row * y_step, 0) for row in range(rows) for col in range(cols)]

    # Get the point for the camera to look at (center of pupils in base mesh)
    v_left_world = obj.matrix_world @ obj.data.vertices[eye_left_idx].co
    v_right_world = obj.matrix_world @ obj.data.vertices[eye_right_idx].co
    pupil_center_base = (v_left_world + v_right_world) / 2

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
    total_poses = len(vertici_gruppo) * len(positionsEye)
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
            direction = pupil_center_base - camera.location
            camera.rotation_mode = 'QUATERNION'
            camera.rotation_quaternion = direction.to_track_quat('-Z', 'Y')
            
            if RENDER:
                bpy.context.scene.render.filepath = bpy.path.abspath(blend_path + f"/PNG/{cam_idx}.png")
                bpy.ops.render.render(write_still=True)

            t0 = time.perf_counter()
            buffer = []

            for i, (x, y, z) in enumerate(positionsEye):
                poseController.location = (x, y, z)
                bpy.context.view_layer.update()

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
                head_quat, head_6d = get_head_pose_relative_to_camera(camera, head_armature, head_bone_name)

                # Project landmarks to 2D
                render = scene.render
                width = render.resolution_x * render.resolution_percentage / 100
                height = render.resolution_y * render.resolution_percentage / 100
                landmark_data = []
                for vi in landmark_indices_base:
                    world_coord = obj_eval.matrix_world @ mesh_eval.vertices[vi].co
                    projected = bpy_extras.object_utils.world_to_camera_view(scene, camera, world_coord)
                    pixel_x = projected.x * width
                    pixel_y = (1 - projected.y) * height
                    landmark_data.append([vi, pixel_x, pixel_y])

                # Build the data row for the CSV
                data_row = [f"{gaze_cam_space.x:.6f}", f"{gaze_cam_space.y:.6f}", f"{gaze_cam_space.z:.6f}"]
                if USE_6D_REPRESENTATION:
                    data_row.extend([f"{val:.6f}" for val in head_6d])
                else:
                    data_row.extend(
                        [f"{head_quat.w:.6f}", f"{head_quat.x:.6f}", f"{head_quat.y:.6f}", f"{head_quat.z:.6f}"])

                for lm_row in landmark_data:
                    data_row.extend([f"{lm_row[1]:.3f}", f"{lm_row[2]:.3f}"])

                if not header_written:
                    headers = ['gaze_x', 'gaze_y', 'gaze_z']
                    if USE_6D_REPRESENTATION:
                        headers.extend([f'head_6d_{i}' for i in range(1, 7)])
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
            print(
                f"  Camera {cam_idx + 1}/{len(vertici_gruppo)} processed in {t1 - t0:.2f}s. Total progress: {progress:.1f}%")

    print(f"\n Dataset generation complete! Data saved to: {output_csv_path}")


# --- RUN SCRIPT ---
if __name__ == "__main__":
    try:
        generate_dataset()
    except (NameError, ValueError, Exception) as e:
        print(f"\n SCRIPT FAILED: {e}")
        # We might re-raise the error here