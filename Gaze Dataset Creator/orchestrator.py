"""
Runs the pending units of a run in parallel, one background Blender process per worker
(see worker.py). Pure Python (no bpy): used by run_headless.py, and later by the panel.
"""
import ast
import json
import os
import signal
import subprocess
import time

import runstore

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
WORKER_SCRIPT = os.path.join(ADDON_DIR, "worker.py")


def read_addon_version(addon_dir=ADDON_DIR):
    """bl_info["version"] of the addon in addon_dir, as "4.0.0". Read from the source
    because scripts run with `--python` cannot import the addon package by name."""
    with open(os.path.join(addon_dir, "__init__.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "bl_info" for t in node.targets):
            return ".".join(str(v) for v in ast.literal_eval(node.value)["version"])
    raise RuntimeError(f"bl_info not found in {addon_dir}/__init__.py")


def available_cpu_count():
    """CPUs this process may use (respects affinity/container limits where Python exposes them)."""
    count = os.process_cpu_count() if hasattr(os, "process_cpu_count") else None
    if count is None and hasattr(os, "sched_getaffinity"):
        count = len(os.sched_getaffinity(0))
    return count or os.cpu_count() or 1


def _launch_worker(blender_bin, blend_file, run_dir, worker_id, units):
    assignment = os.path.join(run_dir, runstore.ASSIGNMENTS_DIR, f"worker_{worker_id}.json")
    with open(assignment, "w", encoding="utf-8") as f:
        json.dump(units, f)
    log = open(os.path.join(runstore.logs_dir(run_dir), f"worker_{worker_id}.log"), "a", encoding="utf-8")
    log.write(f"\n===== worker {worker_id} started {time.strftime('%Y-%m-%d %H:%M:%S')}, {len(units)} units =====\n")
    log.flush()
    cmd = [blender_bin, "-b", blend_file, "-noaudio",
           # One thread per worker: parallelism comes from running several workers, and
           # Blender's default (one thread per core) in each of them would oversubscribe the CPU.
           "-t", "1",
           "--python-exit-code", "1",
           "--python", WORKER_SCRIPT, "--",
           "--run-dir", run_dir, "--assignment", assignment]
    kwargs = {"stdout": log, "stderr": subprocess.STDOUT,
              "env": {**os.environ, "PYTHONUNBUFFERED": "1"}}
    # Own process group: Ctrl+C in the terminal reaches only the orchestrator, which then
    # stops the workers cleanly (STOP file) instead of killing them mid-unit.
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs), log


def _log_tail(path, n_lines=25):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n_lines:])
    except OSError:
        return ""


def _format_duration(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"


def _raise_keyboard_interrupt(signum, frame):
    raise KeyboardInterrupt


def run_workers(blender_bin, blend_file, run_dir, n_workers, poll_interval=2.0, log=print):
    """
    Distributes the pending units of run_dir over n_workers background Blender processes
    and waits for them, printing progress. Ctrl+C asks the workers to stop after their
    current unit. Merges the final CSV when every unit is done; units found corrupted
    while merging are computed again automatically.
    Returns True if the run is complete.
    """
    manifest = runstore.load_manifest(run_dir)
    removed = runstore.clean_temporaries(run_dir, manifest["n_cameras"])
    if removed:
        log(f"[Gaze Dataset Creator] Removed {removed} unit(s) left incomplete by an interrupted session.")
    runstore.clear_stop(run_dir)
    if manifest["config"].get("render") and n_workers > 1:
        log("[Gaze Dataset Creator] Rendering is enabled: using 1 worker.")
        n_workers = 1

    runstore.start_session(run_dir, n_workers)
    try:
        for _attempt in range(2):
            if not _compute_pending(blender_bin, blend_file, run_dir, manifest, n_workers, poll_interval, log):
                return False
            try:
                final = runstore.merge(run_dir)
            except runstore.CorruptedUnitsError as e:
                log(f"[Gaze Dataset Creator] {e} Computing them again...")
                continue
            log(f"[Gaze Dataset Creator] Run complete: {final}")
            return True
        log("[Gaze Dataset Creator] Units are still corrupted after being computed again: check the disk "
            "and the worker logs, then resume the run.")
        return False
    finally:
        runstore.end_session(run_dir)


def _compute_pending(blender_bin, blend_file, run_dir, manifest, n_workers, poll_interval, log):
    """Runs workers until every unit is done (True), or until they stop or fail (False)."""
    total = manifest["total_units"]
    pending = runstore.pending_units(run_dir, manifest)
    if not pending:
        return True

    n_workers = max(1, min(n_workers, len(pending)))
    # Striped assignment: neighbouring units (similar cost) go to different workers
    assignments = [pending[k::n_workers] for k in range(n_workers)]
    log(f"[Gaze Dataset Creator] {len(pending)}/{total} units to compute with {n_workers} worker(s). "
        f"Logs: {runstore.logs_dir(run_dir)}")

    # Blender handles SIGINT itself in background mode, so Ctrl+C would never reach this
    # loop as KeyboardInterrupt: install a Python handler for the duration of the run.
    try:
        previous_sigint = signal.signal(signal.SIGINT, _raise_keyboard_interrupt)
    except ValueError:  # not in the main thread
        previous_sigint = None

    workers = []
    done_at_start = total - len(pending)
    t_start = time.monotonic()
    try:
        for k, units in enumerate(assignments):
            workers.append(_launch_worker(blender_bin, blend_file, run_dir, k, units))
        try:
            last_done = -1
            while any(proc.poll() is None for proc, _ in workers):
                time.sleep(poll_interval)
                done = runstore.count_done_units(run_dir)
                if done != last_done:
                    last_done = done
                    computed = done - done_at_start
                    elapsed = time.monotonic() - t_start
                    eta = f", ETA {_format_duration(elapsed / computed * (total - done))}" if computed else ""
                    log(f"  {done}/{total} units ({done / total * 100:.1f}%), elapsed {_format_duration(elapsed)}{eta}")
        except KeyboardInterrupt:
            log("[Gaze Dataset Creator] Stop requested: workers will stop after their current unit "
                "(press Ctrl+C again to kill them now)...")
            runstore.request_stop(run_dir)
            try:
                for proc, _ in workers:
                    proc.wait()
            except KeyboardInterrupt:
                log("[Gaze Dataset Creator] Killing workers: the units they were computing will be recomputed on resume.")
                for proc, _ in workers:
                    proc.kill()
                for proc, _ in workers:
                    proc.wait()
    finally:
        for _, log_file in workers:
            log_file.close()
        if previous_sigint is not None:
            signal.signal(signal.SIGINT, previous_sigint)

    failed = [k for k, (proc, _) in enumerate(workers) if proc.returncode != 0]
    for k in failed:
        log_path = os.path.join(runstore.logs_dir(run_dir), f"worker_{k}.log")
        log(f"[Gaze Dataset Creator] Worker {k} failed (exit code {workers[k][0].returncode}). "
            f"Last lines of {log_path}:\n{_log_tail(log_path)}")

    remaining = len(runstore.pending_units(run_dir, manifest))
    if remaining:
        log(f"[Gaze Dataset Creator] Run interrupted: {total - remaining}/{total} units done. "
            f"Resume it with --resume.")
        return False
    runstore.clear_stop(run_dir)
    return True
