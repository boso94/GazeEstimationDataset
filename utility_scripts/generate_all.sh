#!/bin/zsh
# Generates the gaze dataset for every character folder in a directory, one character
# at a time, with headless Blender (run_headless.py). Each character folder must contain
# exactly one .blend file (saved with the Gaze Dataset Creator panel settings) and, for
# MetaHumans, its DNA files.
#
#   caffeinate -i zsh generate_all.sh <characters folder> [results folder]
#
# Without a results folder, each character's runs go to <character folder>/Results;
# with it, to <results folder>/<character name>.
#
# Run it again after an interruption: completed characters are skipped and the
# interrupted one is resumed where it stopped. To regenerate a character, rename or
# delete its results folder.
#
# Ctrl+C: the character in progress is paused and the batch stops.
#
# Written for macOS (zsh is the default shell). On Linux, install zsh and set BLENDER
# and SCRIPT, e.g.:
#   BLENDER=/home/gaze/blender-5.1.1-linux-x64/blender \
#   SCRIPT="/home/gaze/blender-5.1.1-linux-x64/portable/scripts/addons/Gaze Dataset Creator/run_headless.py" \
#   zsh generate_all.sh /home/gaze/manichini

# --- Settings (can be overridden with environment variables) -----------------
BLENDER=${BLENDER:-"/Applications/Blender.app/Contents/MacOS/Blender"}
SCRIPT=${SCRIPT:-"$HOME/Library/Application Support/Blender/5.1/scripts/addons/Gaze Dataset Creator/run_headless.py"}
WORKERS=${WORKERS:-8}
COMPRESS=${COMPRESS:-1}        # 1: gzip the final CSV (~0.5 GB instead of ~1.4 GB per MetaHuman)
MIN_FREE_GB=${MIN_FREE_GB:-4}  # do not start a character with less free disk space than this
# ------------------------------------------------------------------------------

CHARACTERS=$1
RESULTS=$2
if [[ -z $CHARACTERS || ! -d $CHARACTERS ]]; then
  echo "Usage: zsh generate_all.sh <characters folder> [results folder]"; exit 2
fi
for f in "$BLENDER" "$SCRIPT"; do
  [[ -e $f ]] || { echo "Not found: $f (set BLENDER / SCRIPT)"; exit 2; }
done

stop=0
trap 'stop=1' INT
typeset -a summary

compress() {      # $1 = results folder of a character
  local csv
  for csv in "$1"/*/dataset_gaze.csv(N); do
    echo "Compressing $csv ..."
    gzip -6 "$csv" || return 1
  done
}

for dir in "$CHARACTERS"/*(/); do
  (( stop )) && break
  name=${dir:t}
  blends=( "$dir"/*.blend(N) )
  if (( ${#blends} != 1 )); then
    summary+=("$name: skipped (expected one .blend, found ${#blends})"); continue
  fi
  out=${RESULTS:+$RESULTS/$name}
  out=${out:-$dir/Results}
  mkdir -p "$out"

  # Already completed (a final CSV exists): skip, compressing it if needed
  if [[ -n $(print -l "$out"/*/dataset_gaze.csv(N) "$out"/*/dataset_gaze.csv.gz(N)) ]]; then
    (( COMPRESS )) && compress "$out"
    summary+=("$name: already done"); continue
  fi

  free_gb=$(( $(df -k "$out" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
  if (( free_gb < MIN_FREE_GB )); then
    summary+=("$name: NOT STARTED, only ${free_gb} GB free (stopping)"); break
  fi

  echo "\n===================== $name ====================="
  # Resume an interrupted run of this character if there is one, otherwise start a new one
  incomplete=( "$out"/*/manifest.json(N) )
  mode=--new
  (( ${#incomplete} )) && mode=--resume
  "$BLENDER" -b "${blends[1]}" --python-exit-code 1 --python "$SCRIPT" -- $mode --workers $WORKERS --results-dir "$out"
  rc=$?
  if (( rc == 2 && ! stop )) && [[ $mode == --resume ]]; then
    echo "No compatible run to resume (settings changed?): starting a new one."
    "$BLENDER" -b "${blends[1]}" --python-exit-code 1 --python "$SCRIPT" -- --new --workers $WORKERS --results-dir "$out"
    rc=$?
  fi

  if (( rc == 0 )); then
    (( COMPRESS )) && compress "$out"
    summary+=("$name: completed")
  elif (( stop )); then
    summary+=("$name: paused (run the script again to resume)")
  elif (( rc == 3 )); then
    summary+=("$name: interrupted, a worker failed (see the logs in $out), will be resumed next time")
  else
    summary+=("$name: ERROR (exit code $rc), see the output above")
  fi
done

echo "\n===================== Summary ====================="
print -l $summary
(( stop )) && echo "Stopped by Ctrl+C: run the script again to continue."
