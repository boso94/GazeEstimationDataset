"""
Development entry point for headless generation: runs the code next to this script, not the
installed addon's copy, so the repository folder can be tested without reinstalling the addon.

    blender -b file.blend --python <addon folder>/run_headless.py -- (--new | --resume) [--workers N]

With the addon installed, use the command instead (same options, see gaze_headless.py):

    blender -c gaze_dataset file.blend (--new | --resume) [--workers N]

Exit codes: 0 completed, 1 script error, 2 invalid arguments or nothing to resume,
3 interrupted or a worker failed.
"""
import os
import sys
import traceback

# Use the modules next to this script, not copies already imported by the installed addon
ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
for _module in ("gaze_headless", "runAnalysis", "runstore", "orchestrator", "config", "intrinsic_matrix"):
    sys.modules.pop(_module, None)
sys.path.insert(0, ADDON_DIR)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    try:
        import gaze_headless
        code = gaze_headless.run(argv, open_blend=False, prog="blender -b file.blend --python run_headless.py --")
    except Exception:
        # Exit with 1 on any error, also without --python-exit-code
        traceback.print_exc()
        code = 1
    sys.exit(code)


main()
