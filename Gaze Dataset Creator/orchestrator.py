"""
Runs the pending units of a run in parallel, one background Blender process per worker
(see worker.py). Pure Python (no bpy): RunController is non-blocking and is driven by a
timer in the addon panel, or by run_workers() (a blocking loop) in run_headless.py.
"""
import ast
import json
import os
import platform
import signal
import subprocess
import threading
import time
from functools import lru_cache

import runstore

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
WORKER_SCRIPT = os.path.join(ADDON_DIR, "worker.py")

# Peak memory of one worker process, measured on the Ada MetaHuman (Blender 5.1, macOS):
# ~450 MB. Rounded up, used only to warn when the chosen workers may not fit in RAM.
WORKER_MEMORY_ESTIMATE = 600 * 1024 ** 2


def read_addon_version(addon_dir=ADDON_DIR):
    """bl_info["version"] of the addon in addon_dir, as "4.0.0". Read from the source
    because scripts run with `--python` cannot import the addon package by name."""
    with open(os.path.join(addon_dir, "__init__.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "bl_info" for t in node.targets):
            return ".".join(str(v) for v in ast.literal_eval(node.value)["version"])
    raise RuntimeError(f"bl_info not found in {addon_dir}/__init__.py")


# --- Machine resources ---

@lru_cache(maxsize=None)
def available_cpu_count():
    """CPUs this process may use (respects affinity/container limits where Python exposes them)."""
    count = os.process_cpu_count() if hasattr(os, "process_cpu_count") else None
    if count is None and hasattr(os, "sched_getaffinity"):
        count = len(os.sched_getaffinity(0))
    return count or os.cpu_count() or 1


@lru_cache(maxsize=None)
def performance_core_count():
    """Performance cores on Apple silicon (efficiency cores are much slower), else None."""
    if platform.system() != "Darwin":
        return None
    try:
        out = subprocess.run(["sysctl", "-n", "hw.perflevel0.physicalcpu"],
                             capture_output=True, text=True, timeout=2)
        return int(out.stdout.strip()) or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def recommended_workers():
    """Default number of workers: the performance cores on Apple silicon, otherwise half the
    logical CPUs (on most x86 machines, the physical cores)."""
    return performance_core_count() or max(1, available_cpu_count() // 2)


def available_memory_bytes():
    """Memory currently available to new processes, or None if it cannot be determined."""
    try:
        system = platform.system()
        if system == "Linux":
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) * 1024
        elif system == "Darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=2).stdout
            page_size = int(out.split("page size of")[1].split()[0])
            pages = {}
            for line in out.splitlines()[1:]:
                key, _, value = line.partition(":")
                pages[key.strip()] = int(value.strip().rstrip(".") or 0)
            free = sum(pages.get(k, 0) for k in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"))
            return free * page_size
        elif system == "Windows":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.ullAvailPhys
    except Exception:
        return None
    return None


def memory_warning(n_workers):
    """A warning string if n_workers may not fit in the available memory, else None."""
    available = available_memory_bytes()
    needed = n_workers * WORKER_MEMORY_ESTIMATE
    if available is not None and needed > available:
        return (f"{n_workers} workers may need ~{needed / 1024 ** 3:.1f} GB, "
                f"only {available / 1024 ** 3:.1f} GB available")
    return None


def format_duration(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"


def _log_tail(path, n_lines=25):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n_lines:])
    except OSError:
        return ""


# --- Run controller ---

class RunController:
    """
    Computes the pending units of a run with N background Blender workers, without blocking:
    call start() once, then poll() periodically until `finished`. The workers load the scene
    snapshot saved in the run folder (runAnalysis.save_scene_snapshot), not the user's file.

    States: running → (stopping) → merging → completed, or stopped / failed. Units found
    corrupted while merging are computed again once. The final CSV is merged in a thread,
    so a large run does not freeze the interface.
    """
    RUNNING = "running"
    STOPPING = "stopping"
    MERGING = "merging"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"

    def __init__(self, blender_bin, run_dir, n_workers, log=print):
        self.blender_bin = blender_bin
        self.run_dir = run_dir
        self.log = log
        self.manifest = runstore.load_manifest(run_dir)
        self.total = self.manifest["total_units"]
        self.n_workers = n_workers
        if self.manifest["config"].get("render") and n_workers > 1:
            self.log("[Gaze Dataset Creator] Rendering is enabled: using 1 worker.")
            self.n_workers = 1
        self.state = None
        self.message = ""
        self.done = 0
        self._workers = []
        self._done_at_start = 0
        self._t_start = time.monotonic()
        self._merge_thread = None
        self._merge_result = None
        self._merge_attempts = 0

    # -- public API --

    @property
    def finished(self):
        return self.state in (self.COMPLETED, self.STOPPED, self.FAILED)

    @property
    def fraction(self):
        return self.done / self.total if self.total else 1.0

    @property
    def eta_seconds(self):
        computed = self.done - self._done_at_start
        if self.state != self.RUNNING or computed <= 0:
            return None
        return (time.monotonic() - self._t_start) / computed * (self.total - self.done)

    @property
    def elapsed_seconds(self):
        return time.monotonic() - self._t_start

    def start(self):
        if not os.path.isfile(runstore.snapshot_path(self.run_dir)):
            raise RuntimeError(f"Scene snapshot missing in '{self.run_dir}' (runAnalysis.save_scene_snapshot).")
        removed = runstore.clean_temporaries(self.run_dir, self.manifest["n_cameras"])
        if removed:
            self.log(f"[Gaze Dataset Creator] Removed {removed} unit(s) left incomplete by an interrupted session.")
        runstore.clear_stop(self.run_dir)
        runstore.start_session(self.run_dir, self.n_workers)
        self.done = runstore.count_done_units(self.run_dir)
        self._launch_pending()

    def poll(self):
        """Advances the state machine; returns the current state."""
        if self.state in (self.RUNNING, self.STOPPING):
            self.done = runstore.count_done_units(self.run_dir)
            if any(proc.poll() is None for proc, _ in self._workers):
                return self.state
            self._workers_exited()
        if self.state == self.MERGING and not self._merge_thread.is_alive():
            self._merge_finished()
        return self.state

    def request_stop(self):
        """Workers stop after their current unit (pause: the run can be resumed)."""
        if self.state == self.RUNNING:
            runstore.request_stop(self.run_dir)
            self.state = self.STOPPING
            self.log("[Gaze Dataset Creator] Stop requested: workers will stop after their current unit...")

    def kill(self):
        """Stops the workers immediately; the units they were computing are recomputed on resume."""
        if self.state in (self.RUNNING, self.STOPPING):
            runstore.request_stop(self.run_dir)
            self.state = self.STOPPING
            for proc, _ in self._workers:
                if proc.poll() is None:
                    proc.kill()
            self.log("[Gaze Dataset Creator] Workers killed.")

    # -- internals --

    def _launch_pending(self):
        pending = runstore.pending_units(self.run_dir, self.manifest)
        if not pending:
            self._start_merge()
            return
        n_workers = max(1, min(self.n_workers, len(pending)))
        # Striped assignment: neighbouring units (similar cost) go to different workers
        assignments = [pending[k::n_workers] for k in range(n_workers)]
        self.log(f"[Gaze Dataset Creator] {len(pending)}/{self.total} units to compute with {n_workers} worker(s). "
                 f"Logs: {runstore.logs_dir(self.run_dir)}")
        self._done_at_start = self.total - len(pending)
        self._t_start = time.monotonic()
        self.state = self.RUNNING
        self._workers = []
        try:
            for k, units in enumerate(assignments):
                self._workers.append(self._launch_worker(k, units))
        except Exception:
            self.kill()
            self._close_logs()
            raise

    def _launch_worker(self, worker_id, units):
        assignment = os.path.join(self.run_dir, runstore.ASSIGNMENTS_DIR, f"worker_{worker_id}.json")
        os.makedirs(os.path.dirname(assignment), exist_ok=True)
        with open(assignment, "w", encoding="utf-8") as f:
            json.dump(units, f)
        log = open(os.path.join(runstore.logs_dir(self.run_dir), f"worker_{worker_id}.log"), "a", encoding="utf-8")
        log.write(f"\n===== worker {worker_id} started {time.strftime('%Y-%m-%d %H:%M:%S')}, {len(units)} units =====\n")
        log.flush()
        cmd = [self.blender_bin, "-b", runstore.snapshot_path(self.run_dir), "-noaudio",
               # One thread per worker: parallelism comes from running several workers, and
               # Blender's default (one thread per core) in each of them would oversubscribe the CPU.
               "-t", "1",
               "--python-exit-code", "1",
               "--python", WORKER_SCRIPT, "--",
               "--run-dir", self.run_dir, "--assignment", assignment]
        kwargs = {"stdout": log, "stderr": subprocess.STDOUT,
                  "env": {**os.environ, "PYTHONUNBUFFERED": "1"}}
        # Own process group: Ctrl+C in the terminal reaches only the orchestrator, which then
        # stops the workers cleanly (STOP file) instead of killing them mid-unit.
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        return subprocess.Popen(cmd, **kwargs), log

    def _close_logs(self):
        for _, log_file in self._workers:
            log_file.close()

    def _workers_exited(self):
        self._close_logs()
        # Also a STOP file created by hand in the run folder (pause without Ctrl+C)
        stop_requested = self.state == self.STOPPING or runstore.stop_requested(self.run_dir)
        failed = [k for k, (proc, _) in enumerate(self._workers) if proc.returncode != 0]
        if not stop_requested:
            for k in failed:
                log_path = os.path.join(runstore.logs_dir(self.run_dir), f"worker_{k}.log")
                self.log(f"[Gaze Dataset Creator] Worker {k} failed (exit code {self._workers[k][0].returncode}). "
                         f"Last lines of {log_path}:\n{_log_tail(log_path)}")
        self.done = runstore.count_done_units(self.run_dir)
        remaining = self.total - self.done
        if remaining == 0:
            self._start_merge()
        elif stop_requested:
            self._finish(self.STOPPED, f"Run paused: {self.done}/{self.total} units done. Resume it to continue.")
        else:
            self._finish(self.FAILED, f"{len(failed)} worker(s) failed, {self.done}/{self.total} units done. "
                                      f"See the logs in {runstore.logs_dir(self.run_dir)}, then resume the run.")

    def _start_merge(self):
        self.state = self.MERGING
        self.log("[Gaze Dataset Creator] All units done, writing the final CSV...")
        self._merge_result = None
        self._merge_thread = threading.Thread(target=self._merge, daemon=True)
        self._merge_thread.start()

    def _merge(self):
        try:
            self._merge_result = ("ok", runstore.merge(self.run_dir))
        except runstore.CorruptedUnitsError as e:
            self._merge_result = ("corrupted", e)
        except Exception as e:
            self._merge_result = ("error", e)

    def _merge_finished(self):
        kind, value = self._merge_result
        if kind == "ok":
            self.done = self.total
            self._finish(self.COMPLETED, f"Run complete: {value}")
        elif kind == "corrupted" and self._merge_attempts == 0:
            self._merge_attempts += 1
            self.log(f"[Gaze Dataset Creator] {value} Computing them again...")
            self.done = runstore.count_done_units(self.run_dir)
            self._launch_pending()
        else:
            self._finish(self.FAILED, f"Could not write the final CSV: {value}")

    def _finish(self, state, message):
        self.state = state
        self.message = message
        if state == self.COMPLETED:
            runstore.clear_stop(self.run_dir)
        runstore.end_session(self.run_dir)
        self.log(f"[Gaze Dataset Creator] {message}")


# --- Blocking loop for the terminal ---

def _raise_keyboard_interrupt(signum, frame):
    raise KeyboardInterrupt


def run_workers(blender_bin, run_dir, n_workers, poll_interval=2.0, log=print):
    """
    Runs a RunController to the end, printing progress. Ctrl+C asks the workers to stop
    after their current unit; a second Ctrl+C kills them. Returns True if the run is complete.
    """
    controller = RunController(blender_bin, run_dir, n_workers, log=log)
    # Blender handles SIGINT itself in background mode, so Ctrl+C would never reach this
    # loop as KeyboardInterrupt: install a Python handler for the duration of the run.
    try:
        previous_sigint = signal.signal(signal.SIGINT, _raise_keyboard_interrupt)
    except ValueError:  # not in the main thread
        previous_sigint = None
    try:
        controller.start()
        last_done = -1
        while not controller.finished:
            try:
                time.sleep(poll_interval)
                controller.poll()
            except KeyboardInterrupt:
                if controller.state == controller.RUNNING:
                    controller.request_stop()
                    log("  (press Ctrl+C again to kill the workers now)")
                else:
                    controller.kill()
                continue
            if controller.state == controller.RUNNING and controller.done != last_done:
                last_done = controller.done
                eta = controller.eta_seconds
                log(f"  {controller.done}/{controller.total} units ({controller.fraction * 100:.1f}%), "
                    f"elapsed {format_duration(controller.elapsed_seconds)}"
                    + (f", ETA {format_duration(eta)}" if eta is not None else ""))
    finally:
        if previous_sigint is not None:
            signal.signal(signal.SIGINT, previous_sigint)
    return controller.state == controller.COMPLETED
