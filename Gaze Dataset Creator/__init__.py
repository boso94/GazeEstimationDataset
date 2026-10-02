bl_info = {
    "name": "Gaze Dataset Creator",
    "author": "Thomas Agostinelli",
    "version": (3, 2, 2),
    "blender": (5, 1, 1),
    "location": "View3D > Sidebar > Character Setup",
    "description": "Setup character, camera, and run dataset generation",
    "category": "Object"
}

import bpy
import importlib
import os
import sys
from typing import List, Union
from mathutils import Vector, Matrix
import math
import bmesh

# ------------------------------------------------------------------------
#  IMPORT moduli (stesso percorso dell'addon)
# ------------------------------------------------------------------------

addon_dir = os.path.dirname(__file__)
if addon_dir not in sys.path:
    sys.path.append(addon_dir)

try:
    import runAnalysis

    importlib.reload(runAnalysis)
except Exception as e:
    print(f"[Character Setup Addon] Impossibile importare runAnalysis: {e}")
    runAnalysis = None

try:
    import config

    importlib.reload(config)
except Exception as e:
    print(f"[Character Setup Addon] Impossibile importare config: {e}")

try:
    import setup

    importlib.reload(setup)
except Exception as e:
    print(f"[Character Setup Addon] Impossibile importare setup: {e}")


# ------------------------------------------------------------------------

# ------------------------------------------------------------------------
#  SEZIONE: proprietÃ 
# ------------------------------------------------------------------------

class CSProperties(bpy.types.PropertyGroup):
    human: bpy.props.StringProperty(
        name="Mesh Name",
        description="Select a mesh in the scene"
    )

    use_testing: bpy.props.BoolProperty(
        name="Fixed camera",
        description="Enable testing mode when generating dataset",
        default=True
    )

    render: bpy.props.BoolProperty(
        name="Render",
        description="Enable rendering when generating dataset",
        default=False
    )

    pre_pose: bpy.props.BoolProperty(
        name="Pre-pose Rendering",
        description="Generate the renderings prior to pose (one render per camera) or after posing (one render per pose per camera)",
        default=True
    )

    col: bpy.props.IntProperty(
        name="Gaze columns",
        description="Sets the number of columns into which to divide the gaze span (or total samples if uniform)",
        default=24,
        min=0
    )

    row: bpy.props.IntProperty(
        name="Gaze rows",
        description="Sets the number of rows into which to divide the gaze span (or total samples if uniform)",
        default=18,
        min=0
    )

    gaze_randomness: bpy.props.FloatProperty(
        name="Gaze rand. (Grid)",
        description="Sets the amount of randomness for grid-based eye poses",
        default=0.0,
        min=0,
        max=1
    )

    gaze_uniform_sampling: bpy.props.BoolProperty(
        name="Uniform Gaze Sampling",
        description="Enable uniform random sampling for gaze positions instead of grid-based",
        default=False
    )

    head_randomness: bpy.props.FloatProperty(
        name="Head rand.",
        description="Sets the amount of randomness in generating head poses",
        default=0.0,
        min=0,
        max=1
    )

    yaw: bpy.props.FloatProperty(
        name="Yaw Range",
        description="Sets the yaw range",
        default=80.0,
        min=0.0,
        max=180.0
    )

    pitch: bpy.props.FloatProperty(
        name="Pitch Range",
        description="Sets the pitch range",
        default=80.0,
        min=0.0,
        max=180.0
    )

    yaw_steps: bpy.props.IntProperty(
        name="Yaw steps",
        description="Sets the number of yaw steps into which to divide the head rotation range",
        default=10,
        min=0
    )

    pitch_steps: bpy.props.IntProperty(
        name="Pitch steps",
        description="Sets the number of pitch steps into which to divide the head rotation range",
        default=10,
        min=0
    )


# ------------------------------------------------------------------------
#  SEZIONE: operatori
# ------------------------------------------------------------------------

class CS_OT_SetupCharacter(bpy.types.Operator):
    bl_idname = "cs.setup_character"
    bl_label = "Setup Character"
    bl_description = "Run setupCharacter on selected mesh"

    def execute(self, context):
        human = context.scene.cs_props.human

        # Reimport dinamico ogni volta che si esegue il comando
        import importlib
        import os
        import sys

        addon_dir = os.path.dirname(__file__)
        if addon_dir not in sys.path:
            sys.path.append(addon_dir)

        try:
            import setup
            importlib.reload(setup)
        except Exception as e:
            self.report({'ERROR'}, f"Cannot import setup: {e}")
            return {'CANCELLED'}

        try:
            if human not in bpy.data.objects:
                self.report({'ERROR'}, f"Mesh '{human}' not found")
                return {'CANCELLED'}
            setup.setupCharacter(human)
            self.report({'INFO'}, f"setupCharacter executed for '{human}'")
        except Exception as e:
            self.report({'ERROR'}, f"Cannot execute setupCharacter()")
        return {'FINISHED'}


class CS_OT_CreateSphere(bpy.types.Operator):
    bl_idname = "cs.create_sphere"
    bl_label = "Setup Sphere"
    bl_description = "Run createSetupSphere on selected mesh"

    def execute(self, context):
        human = context.scene.cs_props.human

        # Reimport dinamico ogni volta che si esegue il comando
        import importlib
        import os
        import sys

        addon_dir = os.path.dirname(__file__)
        if addon_dir not in sys.path:
            sys.path.append(addon_dir)

        try:
            import setup
            importlib.reload(setup)
        except Exception as e:
            self.report({'ERROR'}, f"Cannot import setup: {e}")
            return {'CANCELLED'}

        try:
            if human not in bpy.data.objects:
                self.report({'ERROR'}, f"Mesh '{human}' not found")
                return {'CANCELLED'}
            setup.createSetupSphere(human)
            self.report({'INFO'}, f"createSetupSphere executed for '{human}'")
        except Exception as e:
            self.report({'ERROR'}, f"Cannot execute createSetupSphere()")
        return {'FINISHED'}


class CS_OT_SetupCamera(bpy.types.Operator):
    bl_idname = "cs.setup_camera"
    bl_label = "Setup Camera"
    bl_description = "Run setupCamera"

    def execute(self, context):

        # Reimport dinamico ogni volta che si esegue il comando
        import importlib
        import os
        import sys

        addon_dir = os.path.dirname(__file__)
        if addon_dir not in sys.path:
            sys.path.append(addon_dir)

        try:
            import setup
            importlib.reload(setup)
        except Exception as e:
            self.report({'ERROR'}, f"Cannot import setup: {e}")
            return {'CANCELLED'}

        try:
            human = context.scene.cs_props.human
            setup.setupCamera(human)
            self.report({'INFO'}, "setupCamera executed")
        except Exception as e:
            self.report({'ERROR'}, f"Cannot execute setupCamera(): {e}")
        return {'FINISHED'}


class CS_OT_SetupLights(bpy.types.Operator):
    bl_idname = "cs.setup_lights"
    bl_label = "Setup Lights"
    bl_description = "Run setupLights"

    def execute(self, context):

        # Reimport dinamico ogni volta che si esegue il comando
        import importlib
        import os
        import sys

        addon_dir = os.path.dirname(__file__)
        if addon_dir not in sys.path:
            sys.path.append(addon_dir)

        try:
            import setup
            importlib.reload(setup)
        except Exception as e:
            self.report({'ERROR'}, f"Cannot import setup: {e}")
            return {'CANCELLED'}

        try:
            setup.setup_point_lights()
            self.report({'INFO'}, "setupLights executed")
        except Exception as e:
            self.report({'ERROR'}, f"Cannot execute setupLights()")
        return {'FINISHED'}


class CS_OT_GenerateDataset(bpy.types.Operator):
    bl_idname = "cs.generate_dataset"
    bl_label = "Generate Dataset"
    bl_description = "Run generate_dataset() from runAnalysis.py"

    def execute(self, context):
        props = context.scene.cs_props

        # Reimport dinamico ogni volta che si esegue il comando
        import importlib
        import os
        import sys

        addon_dir = os.path.dirname(__file__)
        if addon_dir not in sys.path:
            sys.path.append(addon_dir)

        try:
            import runAnalysis
            importlib.reload(runAnalysis)
        except Exception as e:
            self.report({'ERROR'}, f"Cannot import runAnalysis: {e}")
            return {'CANCELLED'}

        try:
            # Aggiorna i parametri nel modulo
            runAnalysis.RENDER = props.render
            runAnalysis.maxGazeRand = props.gaze_randomness
            runAnalysis.maxHeadRand = props.head_randomness
            runAnalysis.yaw_range = props.yaw
            runAnalysis.pitch_range = props.pitch
            runAnalysis.yaw_cols = props.yaw_steps
            runAnalysis.pitch_cols = props.pitch_steps

            # Pre-calcolo argomenti
            mediapipe = config.loadMediaPipeIndex(props.human)
            left_eye, right_eye = config.loadEyeCenter(props.human)
            char_rig, eye_rig, head_rig, lar, alt, body_rig = config.loadAnalysisSetup(props.human)
            if props.human.endswith("_head_lod0_mesh"):
                prefix = props.human.removesuffix("_head_lod0_mesh")
                eye_right_obj = prefix + "_eyeRight_lod0_mesh"
                eye_left_obj  = prefix + "_eyeLeft_lod0_mesh"
            else:
                eye_right_obj = None
                eye_left_obj  = None

            # Esecuzione differita FUORI dall'operator context:
            # il rig MetaHuman (face_gui â†’ body_rig) non propaga le modifiche pose
            # durante un operator.execute(). Lo facciamo girare nel normale update loop
            # tramite app.timers, equivalente all'esecuzione di uno script standalone.
            args = (props.human, mediapipe, left_eye, right_eye, char_rig, eye_rig,
                    head_rig, lar, alt, props.use_testing, props.col, props.row,
                    props.pre_pose, props.gaze_uniform_sampling, body_rig,
                    eye_right_obj, eye_left_obj)

            def _deferred():
                try:
                    runAnalysis.generate_dataset(*args)
                    print("[Gaze Dataset Creator] Dataset generation complete")
                except Exception as e:
                    # Full traceback: the bare message alone does not tell which line failed.
                    import traceback
                    print(f"[Gaze Dataset Creator] Error running generate_dataset: {type(e).__name__}: {e}")
                    traceback.print_exc()
                return None  # one-shot timer

            bpy.app.timers.register(_deferred, first_interval=0.05)
            self.report({'INFO'}, "Dataset generation scheduled (running outside operator context)")
        except Exception as e:
            self.report({'ERROR'}, f"Error scheduling generate_dataset: {e}")
            return {'CANCELLED'}

        return {'FINISHED'}


# ------------------------------------------------------------------------
#  SEZIONE: interfaccia grafica (UI Panel)
# ------------------------------------------------------------------------

class CS_PT_MainPanel(bpy.types.Panel):
    bl_label = "Gaze Dataset Creator"
    bl_idname = "CS_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Gaze Dataset Creator"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        props = scene.cs_props

        # --- COMMON SECTION ---
        box_common = layout.box()
        box_common.label(text="Common")
        box_common.prop_search(props, "human", bpy.data, "objects", text="Mesh")

        # --- SETUP SECTION ---
        box_setup = layout.box()
        box_setup.label(text="Setup")
        box_setup.operator("cs.setup_character", icon='USER')
        box_setup.operator("cs.create_sphere", icon='SPHERE')
        box_setup.operator("cs.setup_camera", icon='CAMERA_DATA')
        box_setup.operator("cs.setup_lights", icon='LIGHT_DATA')

        # --- ANALYSIS SECTION ---
        box_analysis = layout.box()
        box_analysis.label(text="Generation")
        box_analysis.prop(props, "col")
        box_analysis.prop(props, "row")
        
        box_analysis.prop(props, "gaze_uniform_sampling")
        
        row_gaze_rand = box_analysis.row()
        row_gaze_rand.enabled = not props.gaze_uniform_sampling
        row_gaze_rand.prop(props, "gaze_randomness")
        
        #box_analysis.prop(props, "gaze_randomness")
        box_analysis.prop(props, "yaw")
        box_analysis.prop(props, "yaw_steps")
        box_analysis.prop(props, "pitch")
        box_analysis.prop(props, "pitch_steps")
        box_analysis.prop(props, "head_randomness")
        box_analysis.prop(props, "use_testing")
        
        box_analysis.prop(props, "render")
        
        row_pre_pose = box_analysis.row()
        row_pre_pose.enabled = props.render
        row_pre_pose.prop(props, "pre_pose")
        
        #box_analysis.prop(props, "pre_pose")
        box_analysis.operator("cs.generate_dataset", icon='PLAY')


# ------------------------------------------------------------------------
#  REGISTRAZIONE ADDON
# ------------------------------------------------------------------------

classes = (
    CSProperties,
    CS_OT_SetupCharacter,
    CS_OT_CreateSphere,
    CS_OT_SetupCamera,
    CS_OT_SetupLights,
    CS_OT_GenerateDataset,
    CS_PT_MainPanel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.cs_props = bpy.props.PointerProperty(type=CSProperties)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.cs_props


if __name__ == "__main__":
    register()