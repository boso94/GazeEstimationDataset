bl_info = {
    "name": "Gaze Dataset Creator",
    "author": "Thomas Agostinelli",
    "version": (4, 2, 0),
    "blender": (5, 1, 1),
    "location": "View3D > Sidebar > Character Setup",
    "description": "Setup character, camera, and run dataset generation",
    "category": "Object"
}

import bpy
import atexit
import importlib
import json
import os
import sys
import time
import traceback
from dataclasses import asdict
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

import runstore  # noqa: E402
import orchestrator  # noqa: E402


# ------------------------------------------------------------------------

# ------------------------------------------------------------------------
#  SEZIONE: proprietÃ 
# ------------------------------------------------------------------------

# Dynamic enum items must stay referenced from Python, otherwise Blender shows garbage labels
_WORKER_ITEMS = []


def _worker_items(self, context):
    if not _WORKER_ITEMS:
        recommended = orchestrator.recommended_workers()
        performance = orchestrator.performance_core_count()
        for n in range(1, orchestrator.available_cpu_count() + 1):
            description = f"Generate with {n} parallel worker process{'es' if n > 1 else ''}"
            if n == recommended:
                description += " (recommended for this machine)"
            if performance and n > performance:
                description += ". Uses efficiency cores too: still faster overall, with smaller gains"
            _WORKER_ITEMS.append((str(n), f"{n} (recommended)" if n == recommended else str(n), description))
    return _WORKER_ITEMS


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
        description="Range of the head turn (left-right), in degrees. Positive yaw turns the head towards the character's left",
        default=80.0,
        min=0.0,
        max=180.0
    )

    pitch: bpy.props.FloatProperty(
        name="Pitch Range",
        description="Range of the head nod (up-down), in degrees. Positive pitch raises the chin",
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

    workers: bpy.props.EnumProperty(
        name="Workers",
        description="Parallel worker processes (CPU cores) used for generation. "
                    "The maximum is the number of CPUs of this machine",
        items=_worker_items,
        # Dynamic items: the default is an index (recommended value - 1)
        default=orchestrator.recommended_workers() - 1,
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


class _Generation:
    """State of the generation running in this Blender session (at most one at a time)."""
    controller = None        # orchestrator.RunController while a run is in progress
    status = ""              # last message shown in the panel
    status_is_error = False
    last_run_dir = None


def _addon_version():
    return ".".join(str(v) for v in bl_info["version"])


def _tag_redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _set_status(message, is_error=False):
    _Generation.status = message
    _Generation.status_is_error = is_error
    _incomplete_runs_cache["time"] = 0.0
    _tag_redraw()


def _poll_generation():
    """Timer: advances the run controller and refreshes the panel until the run ends."""
    controller = _Generation.controller
    if controller is None:
        return None
    try:
        controller.poll()
    except Exception as e:
        traceback.print_exc()
        _Generation.controller = None
        _set_status(f"Generation error: {e}", is_error=True)
        return None
    _tag_redraw()
    if controller.finished:
        _Generation.controller = None
        _set_status(controller.message, is_error=controller.state == controller.FAILED)
        return None
    return 1.0


def _start_generation(n_workers, resume_run_dir=None):
    """
    Validates the scene, creates (or checks the run to resume), saves the scene snapshot the
    workers load and starts them. Runs in a timer, outside the operator context: the MetaHuman
    rig (face_gui → body_rig) does not propagate pose changes during an operator.execute().
    """
    try:
        for module in (runstore, orchestrator, runAnalysis):
            importlib.reload(module)
        props = bpy.context.scene.cs_props
        current = runAnalysis.build_config(props, _addon_version())
        results_dir = runAnalysis.default_results_dir()

        if resume_run_dir:
            manifest = runstore.load_manifest(resume_run_dir)
            diffs = runstore.describe_config_differences(manifest["config"], asdict(current))
            if diffs:
                raise RuntimeError("Cannot resume: the panel settings differ from the run's (run -> current):\n"
                                   + "\n".join(diffs))
            config = runAnalysis.GenerationConfig(**manifest["config"])
            ctx, scene = runAnalysis.inspect_scene(config)
            diffs = runstore.describe_scene_differences(manifest["scene"], json.loads(json.dumps(scene)))
            if diffs:
                raise RuntimeError("Cannot resume: the scene differs from the run's (run -> current):\n"
                                   + "\n".join(diffs))
            run_dir = resume_run_dir
            print(f"[Gaze Dataset Creator] Resuming {run_dir} (seed {manifest['seed']})")
        else:
            print(f"[Gaze Dataset Creator] Seed: {current.seed}")
            ctx, scene = runAnalysis.inspect_scene(current)
            run_dir = runAnalysis.create_run(ctx, scene, results_dir)

        runAnalysis.save_scene_snapshot(run_dir)
        controller = orchestrator.RunController(bpy.app.binary_path, run_dir, n_workers)
        controller.start()
        _Generation.controller = controller
        _Generation.last_run_dir = run_dir
        _set_status("")
        bpy.app.timers.register(_poll_generation, first_interval=1.0, persistent=True)
    except Exception as e:
        traceback.print_exc()
        _set_status(str(e), is_error=True)
    return None  # one-shot timer


def _schedule_generation(operator, context, resume_run_dir=None):
    props = context.scene.cs_props
    if not bpy.data.filepath:
        operator.report({'ERROR'}, "Save the .blend file first: results are written next to it (//Results)")
        return {'CANCELLED'}
    n_workers = 1 if props.render else int(props.workers)
    warning = orchestrator.memory_warning(n_workers)
    if warning:
        operator.report({'WARNING'}, warning)
    _set_status("Preparing the scene...")
    bpy.app.timers.register(lambda: _start_generation(n_workers, resume_run_dir), first_interval=0.05)
    return {'FINISHED'}


class CS_OT_GenerateDataset(bpy.types.Operator):
    bl_idname = "cs.generate_dataset"
    bl_label = "Generate Dataset"
    bl_description = ("Start a new run with the current settings, computed by background worker processes. "
                      "Results go to //Results/<run>/dataset_gaze.csv")

    @classmethod
    def poll(cls, context):
        return _Generation.controller is None

    def execute(self, context):
        return _schedule_generation(self, context)


class CS_OT_ResumeDataset(bpy.types.Operator):
    bl_idname = "cs.resume_dataset"
    bl_label = "Resume"
    bl_description = "Resume this incomplete run (same settings and scene required)"

    run_dir: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _Generation.controller is None

    def execute(self, context):
        return _schedule_generation(self, context, resume_run_dir=self.run_dir)


class CS_OT_PauseDataset(bpy.types.Operator):
    bl_idname = "cs.pause_dataset"
    bl_label = "Pause"
    bl_description = "Stop after the units being computed; the run can be resumed later, also after closing Blender"

    @classmethod
    def poll(cls, context):
        c = _Generation.controller
        return c is not None and c.state == c.RUNNING

    def execute(self, context):
        _Generation.controller.request_stop()
        return {'FINISHED'}


class CS_OT_StopDatasetNow(bpy.types.Operator):
    bl_idname = "cs.stop_dataset_now"
    bl_label = "Stop now"
    bl_description = "Kill the worker processes immediately; the units they were computing are recomputed on resume"

    @classmethod
    def poll(cls, context):
        c = _Generation.controller
        return c is not None and c.state in (c.RUNNING, c.STOPPING)

    def execute(self, context):
        _Generation.controller.kill()
        return {'FINISHED'}


class CS_OT_OpenRunFolder(bpy.types.Operator):
    bl_idname = "cs.open_run_folder"
    bl_label = "Open folder"
    bl_description = "Open the run folder (CSV, manifest, worker logs) in the file manager"

    run_dir: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        bpy.ops.wm.path_open(filepath=self.run_dir)
        return {'FINISHED'}


# Incomplete runs shown in the panel: reading manifests on every redraw would be wasteful
_incomplete_runs_cache = {"time": 0.0, "results_dir": None, "runs": []}


def _incomplete_runs():
    if not bpy.data.filepath:
        return []
    results_dir = bpy.path.abspath(runAnalysis.RESULTS_DIR)
    cache = _incomplete_runs_cache
    if cache["results_dir"] != results_dir or time.monotonic() - cache["time"] > 3.0:
        runs = []
        for run_dir, manifest in runstore.incomplete_runs(results_dir)[:3]:
            runs.append((run_dir, manifest, runstore.count_done_units(run_dir)))
        cache.update(time=time.monotonic(), results_dir=results_dir, runs=runs)
    return cache["runs"]


def _draw_message(layout, message, icon):
    """Labels do not wrap: split long messages over several lines."""
    first = True
    for paragraph in message.splitlines():
        while paragraph:
            line, paragraph = paragraph[:70], paragraph[70:]
            layout.label(text=line, icon=icon if first else 'BLANK1')
            first = False


def _draw_generation(layout, props):
    row = layout.row()
    row.enabled = not props.render and _Generation.controller is None
    row.prop(props, "workers")
    if props.render:
        layout.label(text="Rendering enabled: 1 worker", icon='INFO')

    controller = _Generation.controller
    if controller is not None:
        box = layout.box()
        if controller.state == controller.RUNNING:
            eta = controller.eta_seconds
            text = (f"{controller.done}/{controller.total} units"
                    + (f" - ETA {orchestrator.format_duration(eta)}" if eta is not None else ""))
        elif controller.state == controller.STOPPING:
            text = "Stopping after the current units..."
        else:
            text = "Writing the final CSV..."
        box.progress(factor=controller.fraction, type='BAR', text=text)
        row = box.row()
        row.operator("cs.pause_dataset", icon='PAUSE')
        row.operator("cs.stop_dataset_now", icon='CANCEL')
        box.operator("cs.open_run_folder", icon='FILE_FOLDER').run_dir = controller.run_dir
        return

    layout.operator("cs.generate_dataset", icon='PLAY')
    if _Generation.status:
        _draw_message(layout, _Generation.status, 'ERROR' if _Generation.status_is_error else 'INFO')
        if _Generation.last_run_dir and not _Generation.status_is_error:
            layout.operator("cs.open_run_folder", icon='FILE_FOLDER').run_dir = _Generation.last_run_dir

    runs = _incomplete_runs()
    if runs:
        try:
            current = asdict(runAnalysis.build_config(props, _addon_version()))
        except Exception:
            current = None
        box = layout.box()
        box.label(text="Incomplete runs", icon='RECOVER_LAST')
        for run_dir, manifest, done in runs:
            matches = current is not None and not runstore.describe_config_differences(manifest["config"], current)
            row = box.row()
            row.label(text=f"{os.path.basename(run_dir)}: {done}/{manifest['total_units']} "
                           f"({done / manifest['total_units'] * 100:.0f}%)")
            # Kept clickable when settings differ: pressing it explains what differs
            row.operator("cs.resume_dataset", text="Resume" if matches else "Settings differ",
                         icon='PLAY' if matches else 'ERROR').run_dir = run_dir
            row.operator("cs.open_run_folder", text="", icon='FILE_FOLDER').run_dir = run_dir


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
        
        _draw_generation(box_analysis, props)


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
    CS_OT_ResumeDataset,
    CS_OT_PauseDataset,
    CS_OT_StopDatasetNow,
    CS_OT_OpenRunFolder,
    CS_PT_MainPanel,
)


def _stop_workers_on_exit():
    """Blender is quitting (or the addon is disabled) with a run in progress: workers would
    keep running in the background, so ask them to stop. The run can be resumed later."""
    controller = _Generation.controller
    if controller is not None and not controller.finished:
        controller.request_stop()


def _run_command(argv):
    """`blender -c gaze_dataset file.blend --new ...` (see gaze_headless.py). Blender passes every
    argument after the command name, with no '--', runs it in background mode and exits with the
    returned code; an exception exits with 1."""
    import gaze_headless
    return gaze_headless.run(argv, open_blend=True, prog=f"blender -c {gaze_headless.COMMAND}")


# Handles returned by bpy.utils.register_cli_command, for unregister()
_cli_commands = []


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.cs_props = bpy.props.PointerProperty(type=CSProperties)
    atexit.register(_stop_workers_on_exit)
    import gaze_headless
    _cli_commands.append(bpy.utils.register_cli_command(gaze_headless.COMMAND, _run_command))


def unregister():
    for handle in _cli_commands:
        bpy.utils.unregister_cli_command(handle)
    _cli_commands.clear()
    _stop_workers_on_exit()
    atexit.unregister(_stop_workers_on_exit)
    if bpy.app.timers.is_registered(_poll_generation):
        bpy.app.timers.unregister(_poll_generation)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.cs_props


if __name__ == "__main__":
    register()