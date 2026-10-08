"""
On-disk layout of a generation run. Pure Python (no bpy), shared by the addon, the
headless orchestrator and the worker processes.

    <results_dir>/<YYYYmmdd-HHMMSS>_<config_hash[:8]>/
        manifest.json        config (incl. seed), header, unit counts, status
        units/<unit>/        one folder per completed work unit, one CSV per camera
        units/.tmp-*         unit being written (renamed to <unit> when complete)
        assignments/         units assigned to each worker process
        logs/                one log per worker process
        PNG/                 renders (only when rendering is enabled)
        STOP                 present = workers stop after their current unit
        dataset_gaze.csv     final CSV, written by merge() once every unit is done

A unit folder is written under a temporary name and renamed when complete. The rename
is atomic on Windows, macOS and Linux, so a unit either exists entirely or not at all:
if the process is killed or the computer shuts down, at most the units being written
at that moment are lost, and they are simply computed again on resume.
"""
import csv
import hashlib
import json
import os
import shutil
import time
from datetime import datetime

FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
UNITS_DIR = "units"
ASSIGNMENTS_DIR = "assignments"
LOGS_DIR = "logs"
PNG_DIR = "PNG"
STOP_FILE = "STOP"
FINAL_CSV_NAME = "dataset_gaze.csv"
TMP_PREFIX = ".tmp-"

STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"


# --- Paths ---

def unit_name(unit):
    head_idx, gaze_row = unit
    return f"h{head_idx:05d}_g{gaze_row:05d}"


def camera_file_name(cam_idx):
    return f"cam{cam_idx:03d}.csv"


def unit_dir(run_dir, unit):
    return os.path.join(run_dir, UNITS_DIR, unit_name(unit))


def png_dir(run_dir):
    return os.path.join(run_dir, PNG_DIR)


def logs_dir(run_dir):
    return os.path.join(run_dir, LOGS_DIR)


def final_csv_path(run_dir):
    return os.path.join(run_dir, FINAL_CSV_NAME)


# --- Filesystem helpers ---

def _replace(src, dst, attempts=20, delay=0.25):
    """os.replace with retries: on Windows, antivirus or indexing services can briefly
    lock a file that was just written, making the rename fail with PermissionError."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def _write_json_atomic(path, data):
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    _replace(tmp, path)


# --- Manifest ---

def config_hash(config_dict):
    """Identifies the settings of a run. The seed is excluded: it is drawn at random for
    every new run, and resuming a run reuses the seed stored in its manifest."""
    relevant = {k: v for k, v in config_dict.items() if k != "seed"}
    return hashlib.sha1(json.dumps(relevant, sort_keys=True).encode("utf-8")).hexdigest()


def create_run(results_dir, config_dict, header, n_cameras, n_heads, blend_file):
    """Creates a new run folder with its manifest and returns its path."""
    digest = config_hash(config_dict)
    run_dir = os.path.join(results_dir, f"{datetime.now():%Y%m%d-%H%M%S}_{digest[:8]}")
    for sub in (UNITS_DIR, ASSIGNMENTS_DIR, LOGS_DIR):
        os.makedirs(os.path.join(run_dir, sub))
    if config_dict.get("render"):
        os.makedirs(png_dir(run_dir))
    manifest = {
        "format_version": FORMAT_VERSION,
        "addon_version": config_dict.get("addon_version"),
        "created": datetime.now().isoformat(timespec="seconds"),
        "status": STATUS_RUNNING,
        "blend_file": blend_file,
        "config_hash": digest,
        "seed": config_dict["seed"],
        "config": config_dict,
        "n_cameras": n_cameras,
        "n_heads": n_heads,
        "gaze_rows": config_dict["rows"],
        "samples_per_unit": config_dict["cols"],
        "total_units": n_heads * config_dict["rows"],
        "header": header,
    }
    _write_json_atomic(os.path.join(run_dir, MANIFEST_NAME), manifest)
    return run_dir


def load_manifest(run_dir):
    path = os.path.join(run_dir, MANIFEST_NAME)
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    if manifest.get("format_version") != FORMAT_VERSION:
        raise RuntimeError(f"Run '{run_dir}' has manifest format {manifest.get('format_version')}, "
                           f"this addon reads format {FORMAT_VERSION}.")
    return manifest


def update_manifest(run_dir, **fields):
    manifest = load_manifest(run_dir)
    manifest.update(fields)
    _write_json_atomic(os.path.join(run_dir, MANIFEST_NAME), manifest)
    return manifest


def find_resumable_run(results_dir, config_dict):
    """Most recent incomplete run in results_dir with the same settings (seed excluded), or None."""
    if not os.path.isdir(results_dir):
        return None
    digest = config_hash(config_dict)
    for name in sorted(os.listdir(results_dir), reverse=True):
        run_dir = os.path.join(results_dir, name)
        if not os.path.isfile(os.path.join(run_dir, MANIFEST_NAME)):
            continue
        try:
            manifest = load_manifest(run_dir)
        except (OSError, ValueError, RuntimeError):
            continue
        if manifest["status"] != STATUS_COMPLETED and manifest["config_hash"] == digest:
            return run_dir
    return None


# --- Units ---

def all_units(manifest):
    """Every unit of the run, in canonical order (head pose, then gaze row)."""
    return [(h, r) for h in range(manifest["n_heads"]) for r in range(manifest["gaze_rows"])]


def is_unit_done(run_dir, unit):
    return os.path.isdir(unit_dir(run_dir, unit))


def count_done_units(run_dir):
    try:
        return sum(1 for name in os.listdir(os.path.join(run_dir, UNITS_DIR)) if not name.startswith(TMP_PREFIX))
    except FileNotFoundError:
        return 0


def pending_units(run_dir, manifest):
    return [u for u in all_units(manifest) if not is_unit_done(run_dir, u)]


def write_unit(run_dir, unit, rows_by_camera):
    """Writes one unit (a list of CSV rows per camera) atomically."""
    final = unit_dir(run_dir, unit)
    tmp = os.path.join(run_dir, UNITS_DIR, f"{TMP_PREFIX}{unit_name(unit)}-{os.getpid()}")
    os.makedirs(tmp)
    for cam_idx, rows in enumerate(rows_by_camera):
        with open(os.path.join(tmp, camera_file_name(cam_idx)), "w", newline="") as f:
            csv.writer(f, delimiter=";").writerows(rows)
    if os.path.exists(final):
        # Already written by another process (e.g. a worker left running from an
        # interrupted session): both computed the same deterministic data.
        shutil.rmtree(tmp)
        return
    _replace(tmp, final)


def clean_temporaries(run_dir):
    """Removes units left half-written by interrupted processes. Call only while no worker runs."""
    units_root = os.path.join(run_dir, UNITS_DIR)
    for name in os.listdir(units_root):
        if name.startswith(TMP_PREFIX):
            shutil.rmtree(os.path.join(units_root, name), ignore_errors=True)


# --- Stop request ---

def request_stop(run_dir):
    with open(os.path.join(run_dir, STOP_FILE), "w") as f:
        f.write(datetime.now().isoformat(timespec="seconds"))


def stop_requested(run_dir):
    return os.path.exists(os.path.join(run_dir, STOP_FILE))


def clear_stop(run_dir):
    try:
        os.remove(os.path.join(run_dir, STOP_FILE))
    except FileNotFoundError:
        pass


# --- Final CSV ---

def merge(run_dir, keep_units=False):
    """
    Checks that every unit is complete and concatenates them into dataset_gaze.csv in
    camera → head pose → gaze order. Marks the run as completed and, unless keep_units,
    deletes the unit folders (they would double the disk space used by the run).
    """
    manifest = load_manifest(run_dir)
    units = all_units(manifest)
    missing = [u for u in units if not is_unit_done(run_dir, u)]
    if missing:
        raise RuntimeError(f"Cannot merge run '{run_dir}': {len(missing)}/{len(units)} units are missing "
                           f"(first: {unit_name(missing[0])}).")

    expected_lines = manifest["samples_per_unit"]
    final = final_csv_path(run_dir)
    tmp = f"{final}.tmp-{os.getpid()}"
    with open(tmp, "w", newline="") as out:
        csv.writer(out, delimiter=";").writerow(manifest["header"])
    try:
        with open(tmp, "ab") as out:
            for cam_idx in range(manifest["n_cameras"]):
                for unit in units:
                    path = os.path.join(unit_dir(run_dir, unit), camera_file_name(cam_idx))
                    with open(path, "rb") as f:
                        data = f.read()
                    n_lines = data.count(b"\n")
                    if n_lines != expected_lines:
                        raise RuntimeError(f"Corrupted unit file '{path}': {n_lines} rows, "
                                           f"expected {expected_lines}. Delete its folder and resume the run.")
                    out.write(data)
    except Exception:
        os.remove(tmp)
        raise
    _replace(tmp, final)
    update_manifest(run_dir, status=STATUS_COMPLETED, completed=datetime.now().isoformat(timespec="seconds"))
    if not keep_units:
        shutil.rmtree(os.path.join(run_dir, UNITS_DIR), ignore_errors=True)
        shutil.rmtree(os.path.join(run_dir, ASSIGNMENTS_DIR), ignore_errors=True)
    return final
