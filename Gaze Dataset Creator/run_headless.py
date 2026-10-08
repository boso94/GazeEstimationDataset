"""
Generates the dataset without the Blender interface, in parallel:

    blender -b file.blend --python <addon folder>/run_headless.py -- (--new | --resume) [--workers N]

  --new          start a new run with the settings saved in the .blend (Gaze Dataset Creator panel)
  --resume       resume the most recent incomplete run with the same settings and scene
  --workers N    number of parallel worker processes (default: performance cores on Apple
                 silicon, half the CPUs elsewhere)
  --results-dir  where runs are stored (default: Results folder next to the .blend file)
  --dna-dir      folder containing the character_dna DNA files (head.dna, body.dna), when
                 the paths saved in the .blend are not valid on this machine

The addon and character_dna must be installed and enabled in Blender's preferences.
Press Ctrl+C to stop: workers finish their current unit and the run can be resumed later.
"""
import argparse
import os
import sys
from dataclasses import asdict

import bpy

# Use the modules next to this script, not copies already imported by the installed addon
ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
for _module in ("runAnalysis", "runstore", "orchestrator", "config", "intrinsic_matrix"):
    sys.modules.pop(_module, None)
sys.path.insert(0, ADDON_DIR)

# Flush every line, also when the output is redirected to a file (e.g. `> run.log` on a
# server): otherwise progress stays in Python's buffer until the process exits.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

import orchestrator  # noqa: E402
import runAnalysis  # noqa: E402
import runstore  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(
        prog="blender -b file.blend --python run_headless.py --",
        description="Gaze Dataset Creator: headless, parallel dataset generation.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--new", action="store_true", help="start a new run")
    mode.add_argument("--resume", action="store_true", help="resume the latest incomplete run with the same settings")
    parser.add_argument("--workers", type=int, default=orchestrator.recommended_workers(),
                        help=f"parallel worker processes (this machine: {orchestrator.available_cpu_count()} CPUs, "
                             f"default {orchestrator.recommended_workers()})")
    parser.add_argument("--results-dir", default=None)
    parser.add_argument("--dna-dir", default=None,
                        help="folder with the MetaHuman DNA files (head.dna, body.dna), if the paths saved "
                             "in the .blend do not exist on this machine")
    args = parser.parse_args(argv)

    if not bpy.app.background:
        raise RuntimeError("run_headless.py must be run in background mode: blender -b file.blend --python ...")
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    warning = orchestrator.memory_warning(args.workers)
    if warning:
        print(f"[Gaze Dataset Creator] Warning: {warning}")

    results_dir = os.path.abspath(args.results_dir) if args.results_dir else runAnalysis.default_results_dir()
    if args.dna_dir:
        if not os.path.isdir(args.dna_dir):
            parser.error(f"--dna-dir: '{args.dna_dir}' is not a folder")
        runAnalysis.set_dna_dir(args.dna_dir)
    props = bpy.context.scene.cs_props
    if not props.human:
        raise RuntimeError("No character selected in the Gaze Dataset Creator panel of this .blend file.")
    config = runAnalysis.build_config(props, orchestrator.read_addon_version(ADDON_DIR))

    # Validates the scene and describes it: a run can only be resumed on the same settings and scene
    ctx, scene = runAnalysis.inspect_scene(config)
    resumable, why_not = runstore.find_resumable_run(results_dir, asdict(config), scene)

    if args.resume:
        if resumable is None:
            print(f"[Gaze Dataset Creator] Cannot resume: {why_not}\nUse --new to start a new run.")
            sys.exit(2)
        run_dir = resumable
        manifest = runstore.load_manifest(run_dir)
        print(f"[Gaze Dataset Creator] Resuming {run_dir} (seed {manifest['seed']}, "
              f"{runstore.count_done_units(run_dir)}/{manifest['total_units']} units done)")
    else:
        if resumable is not None:
            manifest = runstore.load_manifest(resumable)
            print(f"[Gaze Dataset Creator] Note: the incomplete run {os.path.basename(resumable)} "
                  f"({runstore.count_done_units(resumable)}/{manifest['total_units']} units) has the same settings; "
                  f"use --resume to continue it instead. Starting a new run as requested.")
        print(f"[Gaze Dataset Creator] Seed: {config.seed}")
        run_dir = runAnalysis.create_run(ctx, scene, results_dir)

    runAnalysis.save_scene_snapshot(run_dir)
    complete = orchestrator.run_workers(bpy.app.binary_path, run_dir, args.workers)
    sys.exit(0 if complete else 3)


main()
