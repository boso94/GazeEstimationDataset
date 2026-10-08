"""
Worker process: computes a list of work units of a run and writes them to the run folder.
Launched by orchestrator.py, one per CPU core in use:

    blender -b file.blend -t 1 --python worker.py -- --run-dir <run> --assignment <units.json>

The configuration (including the seed) comes from the run's manifest, so every worker
produces exactly the data the single-process generation would; the worker refuses to run
if the scene differs from the one recorded in the manifest. Units already present in
the run folder are skipped; the worker stops after its current unit when the run's STOP
file appears.
"""
import argparse
import json
import os
import sys

import bpy

# Use the modules next to this script, not copies already imported by the installed addon
ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
for _module in ("runAnalysis", "runstore", "config", "intrinsic_matrix"):
    sys.modules.pop(_module, None)
sys.path.insert(0, ADDON_DIR)

# Flush every line, also when the output is redirected to a file (e.g. `> run.log` on a
# server): otherwise progress stays in Python's buffer until the process exits.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

import runAnalysis  # noqa: E402
import runstore  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(prog="worker.py")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--assignment", required=True, help="JSON list of [head_idx, gaze_row] units")
    args = parser.parse_args(argv)

    manifest = runstore.load_manifest(args.run_dir)
    config = runAnalysis.GenerationConfig(**manifest["config"])
    with open(args.assignment, encoding="utf-8") as f:
        units = [tuple(u) for u in json.load(f)]
    units = [u for u in units if not runstore.is_unit_done(args.run_dir, u)]
    print(f"[worker {os.getpid()}] {len(units)} units to compute, blend file: {bpy.data.filepath}")

    ctx = runAnalysis.prepare(config)
    if runAnalysis.build_header(ctx) != manifest["header"]:
        raise RuntimeError(
            "The scene does not match the run: the landmark vertex groups differ from those recorded "
            "in the manifest. Was the .blend file modified after the run was created?")
    ctx.png_dir = runstore.png_dir(args.run_dir)

    def on_unit_done(unit, rows_by_camera, seconds):
        runstore.write_unit(args.run_dir, unit, rows_by_camera)
        print(f"[worker {os.getpid()}] unit {runstore.unit_name(unit)} done in {seconds:.2f}s")

    finished = runAnalysis.run_units(ctx, units, on_unit_done,
                                     should_stop=lambda: runstore.stop_requested(args.run_dir),
                                     expected_scene=manifest["scene"])
    print(f"[worker {os.getpid()}] {'finished' if finished else 'stopped on request'}")


main()
