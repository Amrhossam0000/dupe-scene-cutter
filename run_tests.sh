#!/usr/bin/env bash
# Builds a small test video with a repeated shot, runs the tool on it and checks the result.
set -euo pipefail
cd "$(dirname "$0")"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "1/4 building test video (2s bars, 2s animated, 2s bars again)"
ffmpeg -y -hide_banner -v error \
  -f lavfi -i "smptebars=size=320x240:rate=25:duration=2" \
  -f lavfi -i "testsrc2=size=320x240:rate=25:duration=2" \
  -f lavfi -i "smptebars=size=320x240:rate=25:duration=2" \
  -filter_complex "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]" -map "[v]" -pix_fmt yuv420p "$WORK/input.mp4"

echo "2/4 analysing"
python3 dupe_scene_cutter.py "$WORK/input.mp4" --json > "$WORK/report.json"
python3 - "$WORK/report.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
print("   shots:", len(r["shots"]), "duplicates:", r["duplicates"])
assert len(r["shots"]) == 3, "expected 3 shots, got %d" % len(r["shots"])
assert len(r["duplicates"]) == 1, "expected 1 duplicate, got %d" % len(r["duplicates"])
assert r["duplicates"][0]["duplicate_of"] == 0, "duplicate should point at shot 0"
assert r["kept_shots"] == 2, "expected 2 kept shots"
PY

echo "3/4 rendering the cleaned video"
python3 dupe_scene_cutter.py "$WORK/input.mp4" --render "$WORK/clean.mp4" > /dev/null
DUR=$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$WORK/clean.mp4")
python3 - "$DUR" <<'PY'
import sys
d = float(sys.argv[1])
print("   cleaned duration: %.2fs" % d)
assert 3.5 <= d <= 4.6, "expected about 4s after removing the repeat, got %.2fs" % d
PY

echo "4/4 no-duplicate control (different shots must not be flagged)"
ffmpeg -y -hide_banner -v error \
  -f lavfi -i "smptebars=size=320x240:rate=25:duration=2" \
  -f lavfi -i "testsrc2=size=320x240:rate=25:duration=2" \
  -f lavfi -i "color=c=red:size=320x240:rate=25:duration=2" \
  -filter_complex "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]" -map "[v]" -pix_fmt yuv420p "$WORK/control.mp4"
python3 dupe_scene_cutter.py "$WORK/control.mp4" --json > "$WORK/control.json"
python3 - "$WORK/control.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
print("   shots:", len(r["shots"]), "duplicates:", len(r["duplicates"]))
assert not r["duplicates"], "different shots were wrongly flagged as duplicates"
PY

echo "PASS"
