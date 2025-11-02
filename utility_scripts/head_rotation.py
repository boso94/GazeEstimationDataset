import bpy
from math import radians

character_name = "mb_male"
character_rig = "mb_male_rig"
camera_positions_object = "SferaCamere"
controller = "eyes"
head_bone_name = "head"

# --- DATI RELATIVI A YAW E PITCH ---

yaw_range = 45.0
pitch_range = 45.0

yaw_cols = 2
pitch_cols = 2

# --- FINE ---

scene = bpy.context.scene
camera = scene.camera

obj = bpy.data.objects.get(character_name)

armatureController = bpy.data.objects.get(character_rig)

head_armature = bpy.data.objects.get(character_rig)

sfera = bpy.data.objects.get(camera_positions_object)

bpy.context.view_layer.objects.active = armatureController
if bpy.context.object.mode != 'POSE':
    bpy.ops.object.mode_set(mode='POSE')

poseController = armatureController.pose.bones.get(controller)
headController = head_armature.pose.bones.get(head_bone_name)

yaw_min, pitch_min = -yaw_range / 2, -pitch_range / 2
yaw_step = yaw_range / (yaw_cols - 1) if yaw_cols > 1 else 0
pitch_step = pitch_range / (pitch_cols - 1) if pitch_cols > 1 else 0
positionsHead = [(yaw_min + yaw_col * yaw_step, pitch_min + pitch_col * pitch_step, 0) for yaw_col in range(yaw_cols) for pitch_col in range (pitch_cols)]

for j (yaw, pitch, roll) in enumerate(positionsHead):
    headController.rotation_mode = 'XYZ'
    headController.rotation_euler = (radians(pitch), radians(yaw), radians(roll))
    bpy.context.view_layer.update()
