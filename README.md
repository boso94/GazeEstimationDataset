# Gaze Dataset Creator

A Blender addon that generates **synthetic datasets for gaze estimation**.

A MetaHuman character is posed with different head rotations and gaze directions and observed from multiple cameras. For every combination, the addon writes to a CSV file:

- the gaze direction in camera space;
- the head pose (rotation and translation) relative to the camera;
- the camera intrinsics;
- the 2D pixel coordinates of the facial landmarks, indexed as in [MediaPipe Face Mesh](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker).

The annotations are exact by construction, because they are computed from the scene geometry, and the number of combinations is limited only by computing time.

## Features

- **Multi-view.** Each pose (head + gaze) is evaluated once and projected onto every camera: 25 positions on a sphere around the face, or a single fixed camera.
- **Parallel generation.** The work is split across several background Blender processes, one per core. You choose the number of cores in the panel; the maximum depends on the machine.
- **Pause and resume.** A generation can be paused and resumed where it stopped, even days later, after closing Blender or after a crash.
- **Headless mode.** Generation can be started from a terminal without the user interface, for example on a server or a VM with many cores.
- **Reproducibility.** Every run has a *seed* recorded in its manifest. The same settings, scene and seed produce the same CSV, byte for byte, whatever the number of cores and even if the generation was interrupted and resumed.
- **Optional renders.** PNG images (EEVEE) of the poses can be saved as well.

## Requirements

- **Blender 5.1** or later.
- For **MetaHuman** characters: the **`character_dna`** extension, installed and enabled. It drives the facial deformation (RigLogic): without it the eyes do not move, and the addon stops with an explicit error.

## Repository layout

```
Gaze Dataset Creator/      the addon (the folder to install in Blender)
  __init__.py              panel, operators and UI properties
  config.py                vertex indices and rig parameters for each character
  setup.py                 scene preparation (vertex groups, sphere, camera, lights)
  runAnalysis.py           pose evaluation and CSV rows
  runstore.py              run folder: manifest, work units, final CSV
  orchestrator.py          starts and monitors the worker processes
  worker.py                worker process (background Blender)
  gaze_headless.py         generation from the terminal (the `blender -c gaze_dataset` command)
  run_headless.py          the same, running the code next to it (development)
  intrinsic_matrix.py      camera intrinsics
utility_scripts/           helper scripts (visual check of the dataset, landmark indices)
```

## Installation

1. Zip the addon from the repository folder:

   ```bash
   zip -r gaze_dataset_creator.zip "Gaze Dataset Creator" -x "*/__pycache__/*" "*/.DS_Store"
   ```

   On Windows: right-click the `Gaze Dataset Creator` folder → *Compress to ZIP file*.

2. In Blender: **Edit → Preferences → Add-ons → Install from Disk** and select the zip. If an older version is installed, disable and remove it first.
3. The panel appears in **3D Viewport → Sidebar (N key) → Gaze Dataset Creator**.

To install from the command line, without the user interface, see [Setting up a Linux server or VM](#setting-up-a-linux-server-or-vm).

## Scene preparation

### Supported characters

In the panel's **Mesh** field, enter:

| Character | *Mesh* field | Objects expected in the scene |
|---|---|---|
| **MetaHuman** | `<name>_head_lod0_mesh`, e.g. `Ada_head_lod0_mesh` | meshes `<name>_head_lod0_mesh`, `<name>_eyeLeft_lod0_mesh`, `<name>_eyeRight_lod0_mesh`; armatures `<name>_face_gui` (with the `CTRL_C_eye` bone) and `<name>_body_rig` (with the `head` bone) |

MB-Lab characters (`mb_male`, `mb_female`) are still in the code but obsolete: they are no longer maintained or verified.

To add a new character type, add a `case` to every `load*` function in `config.py` and the vertex group creation in `setup.py` (`setupCharacter`).

**MetaHuman.** The character must be managed by `character_dna`, which must have registered its *rig instance*. If generation reports *"character_dna rig instance not found"*, select `<name>_face_gui` in the 3D Viewport, enter Pose Mode once and try again.

### Setup buttons

Once per scene, in the panel's **Setup** section, in this order:

1. **Setup Character.** Creates the vertex groups of landmarks, eyes and pupils on the meshes, then moves the origin of the head mesh to the centre of the face.
2. **Setup Sphere.** Creates the `SferaCamere` object, with the 25 camera positions (`PosizioniCamera` group) and the fixed camera position (`FixedCamera` group).
3. **Setup Camera.** Adds a *Track To* constraint towards the face to the `Camera` object, sets its focal length to 100 mm and, if the scene has no active camera, makes `Camera` the active one.
4. **Setup Lights.** ⚠️ Deletes every light in the scene and creates two point lights.

The scene must have an **active camera**. If it has none, generation stops with a message explaining how to set it (Ctrl+Numpad0).

## Generating from the panel

### Parameters

| Parameter | Meaning |
|---|---|
| **Gaze columns / rows** | Grid of gaze directions: *columns* × *rows* positions of the eye controller for each head pose (default 24 × 18 = 432) |
| **Uniform Gaze Sampling** | Instead of the grid, *columns* × *rows* directions drawn uniformly at random |
| **Gaze rand. (Grid)** | Random variation of the grid positions (a fraction, 0 = none) |
| **Yaw / Pitch Range** | Range of the head rotations, in degrees (default 80°, i.e. from −40° to +40°). **Yaw** turns the head left and right (positive: towards the character's left), **Pitch** nods it (positive: chin up). There is no roll |
| **Yaw / Pitch steps** | Number of rotations per axis (default 10 × 10 = 100 head poses) |
| **Head rand.** | Random variation of the head rotations (a fraction) |
| **Fixed camera** | Use a single camera instead of the 25 positions on the sphere |
| **Render** | Also save PNG renders. With **Pre-pose Rendering**, one render per camera and head pose; without it, one render per combination |
| **Workers** | Parallel processes (cores) to use; see below |

The number of CSV rows is *cameras × head poses × gaze directions*. With the default values and 25 cameras: 25 × 100 × 432 = **1,080,000 rows**, about 1.4 GB with a MetaHuman.

With randomization enabled, **every camera sees the same poses**: each random pose is captured from all positions (multi-view dataset).

### Workers (cores)

The **Workers** menu goes from 1 to the number of CPUs of the machine. The recommended value is marked *(recommended)*:
- on Apple silicon Macs, the number of *performance* cores;
- elsewhere, half the logical CPUs, which on x86 processors is usually the number of physical cores.

When **Render** is enabled, a single worker is always used. If the selected workers may not fit in the available memory (about 0.5 GB each with a MetaHuman), a warning is shown.

### Start, pause and resume

- **Generate Dataset** starts a new run. **Blender stays usable** while it runs, and the panel shows:
  - a progress bar with the estimated time left;
  - **Pause:** the workers stop after the work unit in progress, and the run can be resumed;
  - **Stop now:** the workers are killed immediately; the units they were computing are recomputed on resume;
  - **Open folder:** opens the run folder.
- Incomplete runs are listed in the **Incomplete runs** box, with their progress and a **Resume** button. A run can only be resumed with **the same settings and the same scene** (camera, resolution, camera positions, character geometry, addon version). If something changed, the button reads *Settings differ*, and clicking it shows what changed, for example `setting 'yaw_cols': 10 -> 12`.
- If you close Blender while a run is in progress, the workers stop after their current unit and the run can be resumed.

**You do not need to save the `.blend` file before generating**, as long as it has been saved at least once: results are written next to it. At every start or resume the addon saves a copy of the scene in the run folder (`scene.blend`), which the workers load. The file you are working on is not modified.

## Headless generation (from the terminal)

Generation can run without the user interface, for example on a server with many cores. It uses the settings **saved in the panel of the `.blend` file**: prepare and save the scene in Blender as usual, then run:

```bash
blender -c gaze_dataset scene.blend --new --workers 8
```

`gaze_dataset` is a Blender command registered by the addon: it runs in background mode, without the user interface, and exits with the codes listed in [Progress, pausing and logs](#progress-pausing-and-logs). The addon must be **installed and enabled** in Blender's preferences, otherwise the command does not exist. The command runs the code of the installed addon; to run the code of this repository instead, see [Running the repository code (development)](#running-the-repository-code-development).

### Options

| Option | Meaning |
|---|---|
| `scene.blend` | The `.blend` file to generate from (first argument) |
| `--new` | Start a new run |
| `--resume` | Resume the most recent incomplete run with the same settings and scene. If there is no compatible run, explains what differs |
| `--workers N` | Number of parallel processes. Default: performance cores on Apple silicon, half the CPUs elsewhere |
| `--results-dir DIR` | Where runs are created (default: the `Results` folder next to the `.blend` file) |
| `--dna-dir DIR` | Folder containing the MetaHuman DNA files (`head.dna`, `body.dna`), when the paths saved in the `.blend` file do not exist on this machine. Not needed if the DNA files are next to the `.blend` file. See [Moving a MetaHuman scene to another machine](#moving-a-metahuman-scene-to-another-machine) |

**Exactly one** of `--new` and `--resume` is required, so restarting or resuming is always an explicit choice. With `--new`, if a compatible incomplete run already exists, you are told (*"use --resume to continue it instead"*), but a new run is started anyway.

To see the full help, or to check that the command is available (it must appear in the list):

```bash
blender -c gaze_dataset --help
blender -c help
```

### A short `blender` command

The commands in this README call Blender as `blender`. On macOS Blender is not on the `PATH`, so it is worth adding an alias to `~/.zshrc`:

```bash
alias blender="/Applications/Blender.app/Contents/MacOS/Blender"
```

then open a new terminal or run `source ~/.zshrc`. On Linux, add the same alias to `~/.bashrc`, pointing at the `blender` executable in the folder where you extracted Blender (see [Setting up a Linux server or VM](#setting-up-a-linux-server-or-vm)).

An alias works only as the first word of a command typed in the terminal: with `nohup` (see [Long runs on a server](#long-runs-on-a-server)) or inside scripts, use the full path of the executable, or link it into a folder on the `PATH`, e.g. `ln -s /home/gaze/blender-5.1.1-linux-x64/blender ~/.local/bin/blender`.

| System | Blender executable |
|---|---|
| macOS | `/Applications/Blender.app/Contents/MacOS/Blender` |
| Windows | `C:\Program Files\Blender Foundation\Blender 5.1\blender.exe` |
| Linux | `blender` in the folder where you extracted the archive |

### Examples

**macOS** (with the alias above)

```bash
blender -c gaze_dataset ~/projects/ada.blend --new --workers 8
blender -c gaze_dataset ~/projects/ada.blend --resume
```

**Windows** (PowerShell)

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.1\blender.exe" -c gaze_dataset "D:\projects\ada.blend" --new --workers 8
```

**Linux** (portable installation in `/home/gaze`, as in [Setting up a Linux server](#setting-up-a-linux-server-or-vm))

```bash
cd /home/gaze
./blender-5.1.1-linux-x64/blender -c gaze_dataset scenes/Ada/ada.blend --new --workers 32
```

To **resume** an interrupted run, use the same command with `--resume` instead of `--new`. The number of workers may differ from the previous session.

### Running the repository code (development)

`blender -c gaze_dataset` runs the code of the **installed** addon. To run another copy, such as the `Gaze Dataset Creator` folder of this repository while developing, use the script next to that code. It takes the same options, after `--`:

```bash
blender -b scene.blend --python "Gaze Dataset Creator/run_headless.py" -- --new --workers 8
```

The addon must still be installed and enabled, because it is needed to read the panel settings from the `.blend` file. The installed addon is in:

| System | Installed addon folder |
|---|---|
| macOS | `~/Library/Application Support/Blender/5.1/scripts/addons/Gaze Dataset Creator` |
| Windows | `%APPDATA%\Blender Foundation\Blender\5.1\scripts\addons\Gaze Dataset Creator` |
| Linux | `~/.config/blender/5.1/scripts/addons/Gaze Dataset Creator`, or `<Blender folder>/portable/scripts/addons/Gaze Dataset Creator` in portable mode (see [Setting up a Linux server](#setting-up-a-linux-server-or-vm)) |

### Progress, pausing and logs

The terminal shows the progress of the generation:

```
[Gaze Dataset Creator] 1800/1800 units to compute with 8 worker(s). Logs: .../Results/20261008-111112_a7130aed/logs
  412/1800 units (22.9%), elapsed 1m02s, ETA 3m29s
```

- **Ctrl+C** pauses the run: the workers finish the unit in progress and stop. A second Ctrl+C kills them immediately. Either way, resume the run with `--resume`.
- **Pausing without the terminal:** create an empty file named `STOP` in the run folder. The workers stop after the unit in progress, exactly as with Ctrl+C. This is the easiest way when the generation runs in the background, and it works on every system.
- Each worker writes its own log to `logs/worker_<n>.log` in the run folder. If a worker stops because of an error, the terminal shows the last lines of its log.

**Exit codes:**

| Code | Meaning |
|---|---|
| `0` | Run complete: the final CSV is ready |
| `1` | Error, e.g. invalid scene or missing DNA files |
| `2` | Invalid arguments, or `--resume` with no compatible run to resume |
| `3` | Run interrupted (paused, workers killed or failed): resume it with `--resume` |

### Long runs on a server

To keep the generation running when the SSH session ends, start it inside `tmux` (or `screen`), or with `nohup` and the output redirected to a file:

```bash
cd /home/gaze
nohup ./blender-5.1.1-linux-x64/blender -c gaze_dataset scenes/Ada/ada.blend --new --workers 32 > generation.log 2>&1 &
tail -f generation.log
```

With `tmux`: start a session with `tmux new -s gaze`, run the command inside it, detach with `Ctrl+B` then `D`, and come back later with `tmux attach -t gaze`.

Progress is written to the log line by line. To pause a generation started with `nohup`:
- `kill -INT <pid>`, equivalent to Ctrl+C;
- or create the `STOP` file in the run folder.

### Generating many characters in a batch

`utility_scripts/generate_all.sh` generates every character in a folder, one character at a time. Each subfolder must contain exactly one `.blend` file, saved with the panel settings, and, for MetaHumans, its DNA files:

```
characters/
  ada/      ada.blend  head.dna  body.dna
  aera/     aera.blend head.dna  body.dna
  ...
```

```bash
caffeinate -i zsh utility_scripts/generate_all.sh "/path/to/characters"
```

- Results go to `Results/` inside each character folder. With a second argument, they go to `<results folder>/<character>` instead, e.g. on an external drive: `zsh utility_scripts/generate_all.sh "/path/to/characters" /Volumes/Disk/gaze_dataset`.
- For each character: if a final CSV already exists, it is skipped; if an interrupted run exists, it is resumed; otherwise a new run is started. **To continue after an interruption, run the same command again.** To regenerate a character, rename or delete its results folder.
- The final CSV is compressed with gzip (about 0.5 GB instead of 1.4 GB per MetaHuman with the default settings); pandas reads it directly with `pd.read_csv("dataset_gaze.csv.gz")`.
- **Ctrl+C** pauses the character in progress and stops the batch. A character is not started if less than 4 GB of disk space is free.
- A summary (completed / already done / paused / error) is printed at the end.
- `caffeinate -i` keeps the Mac awake during the batch.

The script uses the `blender -c gaze_dataset` command, so the addon must be installed and enabled. Settings can be overridden with environment variables: `BLENDER` (path of the Blender executable), `WORKERS` (default 8), `COMPRESS` (`0` to keep the plain CSV) and `MIN_FREE_GB`. The defaults are for macOS. On Linux, install `zsh` and set `BLENDER`, as shown at the top of the script.

### Setting up a Linux server or VM

A Linux server or VM does not need a desktop or an installer: Blender for Linux is an archive to extract. The setup below keeps **everything in one work folder**: Blender, its preferences and installed add-ons, the add-on zips and the scenes to process. It uses Blender's *portable* mode: when a folder named `portable` exists next to the Blender executable, Blender stores its preferences, add-ons and extensions there instead of in the user's home folder.

The commands assume Ubuntu or Debian and the work folder `/home/gaze`; adapt them as needed. This procedure was verified on an Ubuntu VM.

```
/home/gaze/
  blender-5.1.1-linux-x64/         Blender
    blender                        the executable
    portable/                      preferences, add-ons and extensions of this Blender
  gaze_dataset_creator.zip
  character_dna.zip
  ada.zip                          a scene to process: ada.blend + head.dna + body.dna
  scenes/Ada/                      the extracted scene; Results/ is created here
```

**1. On your computer: prepare the zips.** The add-on, as in [Installation](#installation):

```bash
zip -r gaze_dataset_creator.zip "Gaze Dataset Creator" -x "*/__pycache__/*" "*/.DS_Store"
```

The `character_dna` extension: use its original zip or rebuild it from the folder where it is installed. The installed folder contains the native libraries for Windows, macOS and Linux. For example, on macOS:

```bash
cd ~/"Library/Application Support/Blender/5.1/extensions/user_default/character_dna"
zip -r ~/character_dna.zip . -x "*__pycache__*" "*.DS_Store"
```

The scene: a folder with the `.blend` file and its DNA files (see [Moving a MetaHuman scene to another machine](#moving-a-metahuman-scene-to-another-machine)), saved with the panel settings you want to generate:

```bash
zip -r ada.zip Ada
```

Copy the zips to the server:

```bash
scp gaze_dataset_creator.zip character_dna.zip ada.zip user@server:/home/gaze/
```

**2. On the server: install Blender.** System libraries that Blender needs even in background mode, and the tools used below:

```bash
sudo apt update && sudo apt install -y wget xz-utils unzip libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libgl1 libegl1
```

Download and extract Blender in the work folder, using the same version as on the computer where the scene was made, then enable portable mode:

```bash
mkdir -p /home/gaze && cd /home/gaze
wget https://download.blender.org/release/Blender5.1/blender-5.1.1-linux-x64.tar.xz
tar -xf blender-5.1.1-linux-x64.tar.xz && rm blender-5.1.1-linux-x64.tar.xz
mkdir blender-5.1.1-linux-x64/portable
```

Check that Blender and its Python start, and that it uses the portable folder:

```bash
./blender-5.1.1-linux-x64/blender -b --python-expr "import bpy, sys; print('PYTHON OK', sys.version.split()[0]); print('USER RESOURCES:', bpy.utils.resource_path('USER'))"
```

It must print `USER RESOURCES: /home/gaze/blender-5.1.1-linux-x64/portable`. If Blender reports `error while loading shared libraries: libXxx.so.N`, a system library is missing: install the package that provides it.

**3. Install the add-ons** (from `/home/gaze`):

```bash
./blender-5.1.1-linux-x64/blender -b --python-expr "import bpy; bpy.ops.preferences.addon_install(filepath='/home/gaze/gaze_dataset_creator.zip', enable_on_install=True); bpy.ops.wm.save_userpref()"
./blender-5.1.1-linux-x64/blender -c extension install-file -r user_default -e /home/gaze/character_dna.zip
```

Two different commands are needed because Gaze Dataset Creator is a classic add-on (installed through Python, then the preferences are saved so it stays enabled), while `character_dna` is an *extension* (Blender 4.2+), which has its own command-line tool. Check both:

```bash
./blender-5.1.1-linux-x64/blender -b --python-expr "import addon_utils, bpy; print('GDC', addon_utils.check('Gaze Dataset Creator')); print('DNA', [m for m in bpy.context.preferences.addons.keys() if 'character_dna' in m]); print('ADDONS', bpy.utils.user_resource('SCRIPTS', path='addons'))"
./blender-5.1.1-linux-x64/blender -c help
```

Expected output: the first command prints

```
GDC (True, True)
DNA ['bl_ext.user_default.character_dna']
ADDONS /home/gaze/blender-5.1.1-linux-x64/portable/scripts/addons
```

and the second lists `gaze_dataset` among the available commands.

**4. Extract the scene and generate:**

```bash
unzip ada.zip -d scenes
nproc && free -m
./blender-5.1.1-linux-x64/blender -c gaze_dataset scenes/Ada/ada.blend --new --workers 4
```

Choose `--workers` from the number of cores (`nproc`) and the available memory (`free -m`), counting about 0.5 GB per worker with a MetaHuman; a warning is printed if they may not fit. The output should include:

- *"head DNA file not found at '…': using '/home/gaze/scenes/Ada/head.dna' next to the .blend file"* (and the same for `body`), if the `.blend` file stores paths of another machine;
- `character_dna rig instance found: OK`;
- the progress, then `Run complete: /home/gaze/scenes/Ada/Results/<run>/dataset_gaze.csv`.

Copy the result back with `scp`, for example:

```bash
scp -r user@server:/home/gaze/scenes/Ada/Results ./
```

For long runs, see [Long runs on a server](#long-runs-on-a-server). To type `blender` instead of `./blender-5.1.1-linux-x64/blender`, see [A short `blender` command](#a-short-blender-command).

### Moving a MetaHuman scene to another machine

The `.blend` file does not contain the MetaHuman **DNA files** (`head.dna`, `body.dna`): the `character_dna` rig instance only stores their paths, and *File → External Data → Pack Resources* does not include them. Without the DNA files the eyes cannot move. If they are missing, generation stops immediately and reports which file was not found.

Copy the DNA files together with the `.blend` file, for example in one folder:

```
ada/
  ada.blend
  head.dna
  body.dna
```

That is all: no options are needed. The DNA files are looked for, in this order:

1. in the folder given with `--dna-dir`, if any;
2. at the paths saved in the `.blend` file (absolute, or relative such as `//head.dna`);
3. next to the `.blend` file, with the same file names as the saved paths. The terminal shows which file is used (*"head DNA file not found at '…': using '…' next to the .blend file"*).

Use `--dna-dir` only when the DNA files are in a different folder from the `.blend` file, e.g. `--dna-dir ~/dna/ada`.

The `face_board.blend` path that Blender lists among the external files of a MetaHuman scene is not needed: the face board data was copied into the `.blend` file when the character was created.

## Output

Each generation creates its own folder in `Results/`, next to the `.blend` file (or in `--results-dir`):

```
Results/
  20261008-111112_a7130aed/        <date-time>_<fingerprint of settings and scene>
    dataset_gaze.csv               the dataset (present once the run is complete)
    manifest.json                  settings, seed, scene description, sessions
    scene.blend                    copy of the scene loaded by the workers
    logs/worker_<n>.log            worker logs
    PNG/                           renders (only when Render is enabled)
    units/                         completed work units (removed when the run completes)
```

Renders are named `cam<c>_head<h>.png` (pre-pose) or `cam<c>_head<h>_pose<i>.png`.

### CSV columns

The separator is `;`, and each row is one *camera position × head pose × gaze sample* combination. There are no index columns: which camera, head pose and gaze sample a row comes from follows from its position (see [Row order](#row-order)).

| Columns | Content |
|---|---|
| `gaze_x`, `gaze_y`, `gaze_z` | Gaze direction in camera space, unit vector |
| `head_tvec_x/y/z` | Position of the origin of the head bone in camera space, in metres |
| `width`, `height` | Size of the rendered image in pixels, written with one decimal (`1920.0`) |
| `fx`, `fy`, `cx`, `cy` | Camera intrinsics in pixels. Before version 4.1.1 they were wrong at resolution percentages other than 100% and for portrait images with the AUTO sensor fit |
| `head_mat_1` … `head_mat_9` | Rotation of the head bone in camera space: 3×3 matrix by columns |
| `<index>_x`, `<index>_y` | Pixel coordinates of each landmark. `<index>` is the MediaPipe Face Mesh index |

Setting `USE_MAT_REPRESENTATION = False` in `runAnalysis.py` writes the head rotation as a quaternion (`head_qw`, `head_qx`, `head_qy`, `head_qz`, with `head_qw` ≥ 0) instead of a matrix.

Every statement in this section and the next ones was checked numerically on the Ada MetaHuman, against a generated CSV and its `manifest.json`.

### Geometry conventions

- **Landmarks.** Pixel coordinates in the rendered image, origin at the **top-left corner**, x to the right and y **downwards**, 3 decimals. The columns hold 59 face landmarks, then the iris landmarks of the character's **right** eye (468 is the centre, 469–472 the contour), then those of the **left** eye (473 is the centre, 474–477 the contour). Within each iris block the columns are not in numeric order (`468, 471, 472, 469, 470` and `473, 476, 477, 474, 475`): read them by name. Every landmark is projected, including those hidden by the face in side views: there is no visibility flag.
- **Camera space.** `head_mat`, `head_tvec` and `gaze` use Blender's camera frame: x to the right, y **up**, z pointing **backwards**, so the camera looks along −z and points in front of it have negative z. To convert to the OpenCV convention (y down, z forward), multiply by `D = diag(1, −1, −1)`: `R_cv = D·R`, `t_cv = D·t`, `gaze_cv = D·gaze`. In OpenCV camera coordinates the pinhole model `u = fx·X/Z + cx`, `v = fy·Y/Z + cy` gives the landmark pixels (within 0.0005 px, the rounding of the CSV). The intrinsics assume square pixels and no lens shift, as in the scenes prepared by **Setup Camera**. One camera is moved over all positions, so they are the same in every row of a run.
- **`head_mat`** is the rotation of the head bone's local axes, a pure rotation, written column by column: `head_mat_1..3` is the first column, `4..6` the second, `7..9` the third. A frontal face does not give the identity: with a MetaHuman looking straight into the camera, `head_mat` is, by rows, `R0 = [[0, 0, −1], [1, 0, 0], [0, −1, 0]]`. `R · R0ᵀ` is the head rotation relative to a face looking into the camera: from the frontal camera it is exactly the yaw and pitch set in the panel; from cameras placed both above (or below) and to the side it also contains a small apparent roll, up to 1.7° with the default sphere.
- **`head_tvec`** is the origin of the head bone, at the top of the neck: on Ada about 6 cm below and 9 cm behind the point between the eyes.
- **`gaze`.** For each eye, the unit vector from the centre of the eyeball (the centroid of all the vertices of the eye mesh, within 3 mm of the eye's rotation pivot) to the iris centre (landmark 468 for the right eye, 473 for the left); then the mean of the two eyes, normalised.

### Head poses and gaze samples

- **Head poses** form a grid of *Yaw steps × Pitch steps*, from −range/2 to +range/2 on each axis, numbered yaw first: `head_idx = yaw_step · pitch_steps + pitch_step`. Yaw turns the head (positive: towards the character's left), pitch nods it (positive: chin up), both from the head bone's rest pose, which looks straight ahead. Pitch is applied in the head's own frame, so the head never rolls. Before version 4.2.0 the axes were wrong: see [Versions](#versions).
- **Gaze samples** are positions of the MetaHuman eye controller `CTRL_C_eye`, whose range is −1 to 1 on both axes: *columns* along x, *rows* along y, numbered row by row: `sample = row · columns + column`. Positive x makes the eyes look towards the character's left, positive y upwards. These are controller units, not degrees: RigLogic maps them to eye rotations non-linearly. On Ada, x = ±1 turns the gaze by about 40°, y = +1 by 30° upwards and y = −1 by 40° downwards; at (0, 0) the gaze points about 2.4° below the head's forward direction. The actual directions are in the `gaze_*` columns.
- **Randomization** (*Head rand.*, *Gaze rand.*) multiplies each grid value by `1 + U(−r, r)`, so values at 0 are never varied. Gaze values pushed beyond ±1 are clamped by RigLogic: with *Gaze rand.* 0.2 about 0.3% of the samples are duplicates.

### Row order

Rows are ordered by camera position, then head pose, then gaze sample. With `n_heads` and `S = gaze_rows × samples_per_unit` (gaze samples per head pose), both from `manifest.json`, the row `r` (counting from 0, header excluded) comes from:

```
camera   = r // (n_heads * S)
head_idx = (r // S) % n_heads
sample   = r % S
```

- Camera `c` is the `c`-th vertex, in index order, of the `PosizioniCamera` group of `SferaCamere`. Its 4×4 world matrix (by rows) is `manifest.json → scene.camera_matrices[c]`. With the default sphere, camera 9 (vertex 265, the one used by **Fixed camera**) faces the character.
- Rows with the same `head_idx` and `sample` are **the same posed face** seen from different camera positions: the randomness never depends on the camera.
- Renders are `PNG/cam<c>_head<h>_pose<i>.png`, where `<i>` is `sample`: the image of row `(c · n_heads + h) · S + i`. With **Pre-pose Rendering**, `PNG/cam<c>_head<h>.png`, one per camera and head pose, taken after posing the head and before posing the eyes, which are still where the previous sample left them.

### Publishing a dataset

Publish each CSV together with its **`manifest.json`**. The CSV alone does not say where the cameras were, which settings and seed produced it, or with which addon version: the manifest holds the settings, the seed, the counts used in [Row order](#row-order), the world matrix of every camera position and the scene description.

### Reproducibility

The seed of each run is drawn at random and saved in `manifest.json`. With the same settings, scene and seed, the CSV is identical byte for byte, regardless of the number of workers and of interruptions. With randomization set to 0, the result does not depend on the seed.

This holds on the same machine, or on machines with the same processor architecture. Between different architectures (for example an Apple silicon Mac and an x86 Linux server), the mesh deformation is computed with floating-point libraries built for each architecture. As a result, the last digit of some landmark pixel coordinates can differ by ±0.001 pixels; in a test, 1.7% of the landmark values were affected. Gaze directions, head poses and camera intrinsics were identical. The run fingerprint is the same, so a run can be started on one machine and resumed on another.

## Performance

Measured on a MacBook Pro M4 Pro (8 performance + 4 efficiency cores), with the Ada MetaHuman, 25 cameras and 1000 work units (300,000 rows). Times include starting the processes and writing the final CSV.

| Workers | 1 | 2 | 4 | 8 | 10 | 12 |
|---|---|---|---|---|---|---|
| Time | 327 s | 176 s | 92 s | 62 s | 55 s | 52 s |
| Speed-up | 1× | 1.9× | 3.6× | 5.3× | 5.9× | 6.3× |

Each worker uses about 450 MB of RAM. Evaluating a pose costs much more than projecting it, so the time depends mostly on the number of poses (head poses × gaze directions) and little on the number of cameras.

## Utility scripts

- **`utility_scripts/visualize_dataset.py`**: visual check of the dataset outside Blender. Install its dependencies with `pip install -r utility_scripts/requirements.txt`. For each row it draws the landmarks and the gaze arrow, optionally over the PNG renders, and saves a summary collage. Set the paths (`CSV_PATH`, `OUTPUT_DIR`, `PNG_DIR`) at the top of the file, then run `python visualize_dataset.py`.
- **`utility_scripts/generate_all.sh`**: batch generation of every character in a folder; see [Generating many characters in a batch](#generating-many-characters-in-a-batch).
- **`utility_scripts/landmark_metahuman`**, **`vertexGroups.txt`**: lists of vertex and landmark indices used to build `config.py`.
- **`utility_scripts/checkCentri.py`**, **`head_rotation.py`**, **`printer.py`**: small scripts to run from Blender's Text Editor to check vertex groups and head rotations.

## Known limitations

- **Rendering** uses EEVEE, which needs a graphics context (GPU). On a server without a user interface, generate the CSV only.
- Headless mode and parallel generation have been verified on macOS and on an x86 Linux VM (Ubuntu). Windows is supported by the code but has not been tested in practice for parallel and headless generation; in particular, Ctrl+C on Windows has not been tried, while the `STOP` file works on every system.
- A run started with one version of the addon **cannot be resumed with a different version**. This is intentional, so that one dataset never mixes data produced by different code.

## Versions

- **4.2.0**: head rotation axes fixed for MetaHuman characters. *Yaw* used to tilt the head towards the shoulders (a roll) and *Pitch* turned it left and right, so the head never nodded. Now *Yaw* turns the head, *Pitch* nods it, and there is no roll. MetaHuman datasets generated with earlier versions contain turned and tilted heads, but no nodding.
- **4.1.1**: camera intrinsics (`fx`, `fy`, `cx`, `cy`) fixed. The resolution percentage was applied twice, and the AUTO sensor fit was treated as horizontal, so they were wrong at percentages other than 100% and for portrait images. Landmarks, gaze and head pose were never affected, nor were 1920×1080 scenes at 100%.
- **4.1.0**: the `blender -c gaze_dataset` command for headless generation.
- **4.0.0**: multi-view generation (each pose evaluated once and projected onto every camera), parallel background workers, run folders with pause and resume, headless generation, Linux server support.
