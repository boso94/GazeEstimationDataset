"""
On-disk layout of a generation run. Pure Python (no bpy), shared by the addon, the
headless orchestrator and the worker processes.

    <results_dir>/<YYYYmmdd-HHMMSS>_<fingerprint[:8]>/
        manifest.json        config (incl. seed), scene description, header, unit counts,
                             status, sessions
        scene.blend          copy of the scene the workers load (saved at every start/resume)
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
import platform
import shutil
import time
from datetime import datetime

FORMAT_VERSION = 2
MANIFEST_NAME = "manifest.json"
UNITS_DIR = "units"
ASSIGNMENTS_DIR = "assignments"
LOGS_DIR = "logs"
PNG_DIR = "PNG"
STOP_FILE = "STOP"
FINAL_CSV_NAME = "dataset_gaze.csv"
SNAPSHOT_NAME = "scene.blend"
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


def snapshot_path(run_dir):
    return os.path.join(run_dir, SNAPSHOT_NAME)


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

class CorruptedUnitsError(RuntimeError):
    """Raised by merge() after deleting units whose files are incomplete or malformed."""
    def __init__(self, units, details):
        super().__init__(f"{len(units)} corrupted unit(s) deleted, they must be computed again. "
                         f"First problem: {details}")
        self.units = units


def _without_seed(config_dict):
    return {k: v for k, v in config_dict.items() if k != "seed"}


def fingerprint(config_dict, scene):
    """
    Identifies what a run generates: every setting (GenerationConfig, seed excluded) plus the
    scene description (runAnalysis.scene_info). Two runs with the same fingerprint produce the
    same data for the same seed, so an interrupted run can be resumed when the fingerprint of
    the current settings and scene matches. The seed is excluded because it is drawn at random
    for every new run, and resuming reuses the seed stored in the manifest.
    """
    data = {"config": _without_seed(config_dict), "scene": scene}
    return hashlib.sha1(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


def _short(value, limit=60):
    text = json.dumps(value) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[:limit - 3] + "..."


def describe_config_differences(old_config, new_config):
    """Human-readable list of the settings that differ (seed excluded)."""
    old, new = _without_seed(old_config), _without_seed(new_config)
    return [f"setting '{key}': {_short(old.get(key))} -> {_short(new.get(key))}"
            for key in sorted(set(old) | set(new)) if old.get(key) != new.get(key)]


def describe_scene_differences(old_scene, new_scene):
    """Human-readable list of what differs between two scene_info() descriptions."""
    diffs = []
    for section in ("camera", "render"):
        old, new = old_scene.get(section, {}), new_scene.get(section, {})
        diffs += [f"{section}.{key}: {old.get(key)} -> {new.get(key)}"
                  for key in sorted(set(old) | set(new)) if old.get(key) != new.get(key)]
    old_cams, new_cams = old_scene.get("camera_matrices", []), new_scene.get("camera_matrices", [])
    if len(old_cams) != len(new_cams):
        diffs.append(f"number of camera positions: {len(old_cams)} -> {len(new_cams)}")
    elif old_cams != new_cams:
        changed = [i for i, (a, b) in enumerate(zip(old_cams, new_cams)) if a != b]
        diffs.append(f"camera position/orientation changed for {len(changed)} camera(s) (first: camera {changed[0]}): "
                     f"sphere, camera constraint or character position")
    old_meshes, new_meshes = old_scene.get("meshes", {}), new_scene.get("meshes", {})
    for name in sorted(set(old_meshes) | set(new_meshes)):
        old, new = old_meshes.get(name), new_meshes.get(name)
        if old is None or new is None:
            diffs.append(f"mesh '{name}': {'added' if old is None else 'missing'}")
        elif old != new:
            what = [k for k in ("geometry", "matrix_world") if old.get(k) != new.get(k)]
            diffs.append(f"mesh '{name}': {' and '.join(what)} changed")
    return diffs


def create_run(results_dir, config_dict, scene, header, n_cameras, n_heads, blend_file):
    """Creates a new run folder with its manifest and returns its path."""
    digest = fingerprint(config_dict, scene)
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
        "fingerprint": digest,
        "seed": config_dict["seed"],
        "config": config_dict,
        "scene": scene,
        "n_cameras": n_cameras,
        "n_heads": n_heads,
        "gaze_rows": config_dict["rows"],
        "samples_per_unit": config_dict["cols"],
        "total_units": n_heads * config_dict["rows"],
        "header": header,
        "sessions": [],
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


def incomplete_runs(results_dir):
    """(run_dir, manifest) of every incomplete run in results_dir, most recent first."""
    runs = []
    if not os.path.isdir(results_dir):
        return runs
    for name in sorted(os.listdir(results_dir), reverse=True):
        run_dir = os.path.join(results_dir, name)
        if not os.path.isfile(os.path.join(run_dir, MANIFEST_NAME)):
            continue
        try:
            manifest = load_manifest(run_dir)
        except (OSError, ValueError, KeyError, RuntimeError):
            continue
        if manifest["status"] != STATUS_COMPLETED:
            runs.append((run_dir, manifest))
    return runs


def find_resumable_run(results_dir, config_dict, scene):
    """
    Looks for the most recent incomplete run generated with the same settings on the same
    scene. Returns (run_dir, None) if found, otherwise (None, explanation) where explanation
    describes why the most recent incomplete run (if any) cannot be resumed.
    """
    runs = incomplete_runs(results_dir)
    digest = fingerprint(config_dict, scene)
    for run_dir, manifest in runs:
        if manifest["fingerprint"] == digest:
            return run_dir, None
    if not runs:
        return None, f"there are no incomplete runs in '{results_dir}'"
    run_dir, manifest = runs[0]
    diffs = (describe_config_differences(manifest["config"], config_dict)
             + describe_scene_differences(manifest["scene"], scene))
    return None, (f"the most recent incomplete run, '{os.path.basename(run_dir)}', was generated with different "
                  f"settings or scene (run -> current):\n  " + "\n  ".join(diffs))


def start_session(run_dir, n_workers):
    """Records in the manifest that a generation session (start or resume) began."""
    manifest = load_manifest(run_dir)
    manifest["sessions"].append({
        "started": datetime.now().isoformat(timespec="seconds"),
        "host": platform.node(),
        "platform": platform.platform(),
        "workers": n_workers,
        "units_done_at_start": count_done_units(run_dir),
    })
    _write_json_atomic(os.path.join(run_dir, MANIFEST_NAME), manifest)


def end_session(run_dir):
    manifest = load_manifest(run_dir)
    if manifest["sessions"]:
        manifest["sessions"][-1]["ended"] = datetime.now().isoformat(timespec="seconds")
        # A completed run's unit folders are already deleted by merge()
        manifest["sessions"][-1]["units_done_at_end"] = (
            manifest["total_units"] if manifest["status"] == STATUS_COMPLETED else count_done_units(run_dir))
        _write_json_atomic(os.path.join(run_dir, MANIFEST_NAME), manifest)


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


def clean_temporaries(run_dir, n_cameras):
    """
    Removes units left half-written by interrupted processes, and unit folders without one
    file per camera (cannot happen with the atomic rename, but a manually edited or damaged
    folder would otherwise only be detected at merge time). Call only while no worker runs.
    Returns the number of removed folders.
    """
    units_root = os.path.join(run_dir, UNITS_DIR)
    expected = {camera_file_name(c) for c in range(n_cameras)}
    removed = 0
    for name in os.listdir(units_root):
        path = os.path.join(units_root, name)
        if name.startswith(TMP_PREFIX) or not os.path.isdir(path) or set(os.listdir(path)) != expected:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                os.remove(path)
            removed += 1
    return removed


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
    Concatenates the units into dataset_gaze.csv in camera → head pose → gaze order, checking
    that every unit file has the expected number of rows and fields. Corrupted units are
    deleted and CorruptedUnitsError is raised (resume the run to compute them again). On
    success marks the run as completed and, unless keep_units, deletes the unit folders
    (they would double the disk space used by the run).
    """
    manifest = load_manifest(run_dir)
    units = all_units(manifest)
    missing = [u for u in units if not is_unit_done(run_dir, u)]
    if missing:
        raise RuntimeError(f"Cannot merge run '{run_dir}': {len(missing)}/{len(units)} units are missing "
                           f"(first: {unit_name(missing[0])}).")

    expected_lines = manifest["samples_per_unit"]
    expected_separators = expected_lines * (len(manifest["header"]) - 1)
    final = final_csv_path(run_dir)
    tmp = f"{final}.tmp-{os.getpid()}"
    corrupted = {}
    with open(tmp, "w", newline="") as out:
        csv.writer(out, delimiter=";").writerow(manifest["header"])
    try:
        with open(tmp, "ab") as out:
            for cam_idx in range(manifest["n_cameras"]):
                for unit in units:
                    if unit in corrupted:
                        continue
                    path = os.path.join(unit_dir(run_dir, unit), camera_file_name(cam_idx))
                    try:
                        with open(path, "rb") as f:
                            data = f.read()
                    except OSError as e:
                        corrupted[unit] = f"{path}: {e}"
                        continue
                    n_lines, n_separators = data.count(b"\n"), data.count(b";")
                    if n_lines != expected_lines or n_separators != expected_separators:
                        corrupted[unit] = (f"{path}: {n_lines} rows / {n_separators} separators, "
                                           f"expected {expected_lines} / {expected_separators}")
                        continue
                    if not corrupted:
                        out.write(data)
    except Exception:
        os.remove(tmp)
        raise
    if corrupted:
        os.remove(tmp)
        for unit in corrupted:
            shutil.rmtree(unit_dir(run_dir, unit), ignore_errors=True)
        raise CorruptedUnitsError(sorted(corrupted), next(iter(corrupted.values())))
    _replace(tmp, final)
    update_manifest(run_dir, status=STATUS_COMPLETED, completed=datetime.now().isoformat(timespec="seconds"))
    if not keep_units:
        shutil.rmtree(os.path.join(run_dir, UNITS_DIR), ignore_errors=True)
        shutil.rmtree(os.path.join(run_dir, ASSIGNMENTS_DIR), ignore_errors=True)
    return final
