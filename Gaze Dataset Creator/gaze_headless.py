"""
Headless, parallel generation: the logic behind both command-line entry points.

    blender -c gaze_dataset file.blend (--new | --resume) [options]
    blender -b file.blend --python <addon folder>/run_headless.py -- (--new | --resume) [options]

The first is a Blender command registered by the addon (see register() in __init__.py): no
'--', no '--python-exit-code' and no script path; it runs the code of the *installed* addon.
The second runs the code next to run_headless.py, for development: the repository folder can
be run without reinstalling the addon.

  --new          start a new run with the settings saved in the .blend (Gaze Dataset Creator panel)
  --resume       resume the most recent incomplete run with the same settings and scene
  --workers N    number of parallel worker processes (default: performance cores on Apple
                 silicon, half the CPUs elsewhere)
  --results-dir  where runs are stored (default: Results folder next to the .blend file)
  --dna-dir      folder containing the character_dna DNA files (head.dna, body.dna), when
                 the paths saved in the .blend are not valid on this machine

The addon and character_dna must be installed and enabled in Blender's preferences.
Press Ctrl+C to stop: workers finish their current unit and the run can be resumed later.

Exit codes: 0 completed, 1 script error, 2 invalid arguments or nothing to resume,
3 interrupted or a worker failed.
"""
import argparse
import os
import sys
from dataclasses import asdict

import bpy

import orchestrator
import runAnalysis
import runstore

COMMAND = "gaze_dataset"

EXIT_COMPLETED = 0
EXIT_INVALID = 2
EXIT_INTERRUPTED = 3


def _parser(prog, with_blend):
    # Usage written out: argparse lists positional arguments last, while the .blend file
    # comes first on the command line.
    parser = argparse.ArgumentParser(
        prog=prog,
        usage=f"{prog} {'file.blend ' if with_blend else ''}(--new | --resume) [options]",
        description="Gaze Dataset Creator: headless, parallel dataset generation with the settings "
                    "saved in the panel of the .blend file.")
    if with_blend:
        parser.add_argument("blend", metavar="file.blend", help="the .blend file to generate from")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--new", action="store_true", help="start a new run")
    mode.add_argument("--resume", action="store_true", help="resume the latest incomplete run with the same settings")
    parser.add_argument("--workers", type=int, default=orchestrator.recommended_workers(),
                        help=f"parallel worker processes (this machine: {orchestrator.available_cpu_count()} CPUs, "
                             f"default {orchestrator.recommended_workers()})")
    parser.add_argument("--results-dir", default=None,
                        help="where runs are stored (default: the Results folder next to the .blend file)")
    parser.add_argument("--dna-dir", default=None,
                        help="folder with the MetaHuman DNA files (head.dna, body.dna), if the paths saved "
                             "in the .blend do not exist on this machine")
    return parser


def run(argv, open_blend, prog):
    """
    Parses argv and generates. Returns the process exit code.
    open_blend: True for the Blender command, where the .blend file is the first argument and
    is opened here; False for run_headless.py, where Blender has already opened it.
    """
    # Flush every line, also when the output is redirected to a file (e.g. nohup on a
    # server): otherwise progress stays in Python's buffer and shows up in blocks.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)

    parser = _parser(prog, with_blend=open_blend)
    try:
        args = parser.parse_args(argv)
        if args.workers < 1:
            parser.error("--workers must be at least 1")
        if args.dna_dir and not os.path.isdir(args.dna_dir):
            parser.error(f"--dna-dir: '{args.dna_dir}' is not a folder")
        if open_blend and not os.path.isfile(args.blend):
            parser.error(f"'{args.blend}' is not a file")
    except SystemExit as e:
        # argparse exits on errors (2) and after --help (0). Inside a Blender command an
        # exception would always become exit code 1.
        return e.code if isinstance(e.code, int) else EXIT_INVALID

    if not bpy.app.background:
        raise RuntimeError("Headless generation must run in background mode: "
                           "blender -b file.blend --python run_headless.py ...")
    if open_blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(args.blend))
    warning = orchestrator.memory_warning(args.workers)
    if warning:
        print(f"[Gaze Dataset Creator] Warning: {warning}")

    results_dir = os.path.abspath(args.results_dir) if args.results_dir else runAnalysis.default_results_dir()
    if args.dna_dir:
        runAnalysis.set_dna_dir(args.dna_dir)
    props = getattr(bpy.context.scene, "cs_props", None)
    if props is None:
        raise RuntimeError("The Gaze Dataset Creator addon is not enabled in this Blender's preferences.")
    if not props.human:
        raise RuntimeError("No character selected in the Gaze Dataset Creator panel of this .blend file.")
    config = runAnalysis.build_config(props, orchestrator.read_addon_version(orchestrator.ADDON_DIR))

    # Validates the scene and describes it: a run can only be resumed on the same settings and scene
    ctx, scene = runAnalysis.inspect_scene(config)
    resumable, why_not = runstore.find_resumable_run(results_dir, asdict(config), scene)

    if args.resume:
        if resumable is None:
            print(f"[Gaze Dataset Creator] Cannot resume: {why_not}\nUse --new to start a new run.")
            return EXIT_INVALID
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
    return EXIT_COMPLETED if complete else EXIT_INTERRUPTED
