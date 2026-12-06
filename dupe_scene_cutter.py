#!/usr/bin/env python3
"""dupe-scene-cutter: find repeated shots in a video and (optionally) cut them out.

How it works
------------
1. ffmpeg scans the video for scene changes and splits it into shots.
2. A second pass samples frames at a fixed rate and turns each frame into a
   64-bit perceptual hash (dHash) in pure Python.
3. Every shot is compared with the shots before it. A shot whose frames match
   an earlier shot is reported as a duplicate.
4. With --render the kept shots are cut and joined back into one file.

Only python3 (standard library) and ffmpeg/ffprobe are needed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import List, Optional, Sequence, Tuple

FRAME_W, FRAME_H = 9, 8          # 9x8 grey frame -> 8x8 dHash bits
FRAME_BYTES = FRAME_W * FRAME_H


def run(cmd: Sequence[str], binary: bool = False) -> bytes:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(
            "command failed: %s\n%s" % (" ".join(cmd), proc.stderr.decode("utf-8", "replace")[-800:])
        )
    return proc.stdout if binary else proc.stdout


def probe_duration(path: str) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=noprint_wrappers=1:nokey=1", path])
    return float(out.decode().strip())


def has_audio(path: str) -> bool:
    out = run(["ffprobe", "-v", "error", "-select_streams", "a",
               "-show_entries", "stream=index", "-of", "csv=p=0", path])
    return bool(out.decode().strip())


def scene_cuts(path: str, threshold: float) -> List[float]:
    """Timestamps (seconds) of hard cuts detected by ffmpeg's scene score."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", path,
         "-filter:v", "select='gt(scene,%s)',showinfo" % threshold,
         "-an", "-f", "null", os.devnull],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError("scene scan failed:\n%s" % proc.stderr.decode("utf-8", "replace")[-800:])
    text = proc.stderr.decode("utf-8", "replace")
    return sorted(float(m) for m in re.findall(r"pts_time:([0-9]*\.?[0-9]+)", text))


def frame_hashes(path: str, fps: float) -> List[Tuple[float, int]]:
    """Sample the video at `fps` and return [(timestamp, 64-bit dHash), ...]."""
    raw = run(["ffmpeg", "-v", "error", "-i", path, "-an",
               "-vf", "fps=%s,scale=%d:%d:flags=area,format=gray" % (fps, FRAME_W, FRAME_H),
               "-f", "rawvideo", "-"], binary=True)
    frames: List[Tuple[float, int]] = []
    for i in range(len(raw) // FRAME_BYTES):
        chunk = raw[i * FRAME_BYTES:(i + 1) * FRAME_BYTES]
        bits = 0
        for row in range(FRAME_H):
            base = row * FRAME_W
            for col in range(FRAME_W - 1):
                bits = (bits << 1) | (1 if chunk[base + col] > chunk[base + col + 1] else 0)
        frames.append(((i + 0.5) / fps, bits))
    return frames


def build_shots(cuts: Sequence[float], duration: float, min_shot: float) -> List[Tuple[float, float]]:
    edges = [0.0] + [c for c in cuts if 0.0 < c < duration] + [duration]
    shots: List[Tuple[float, float]] = []
    for start, end in zip(edges, edges[1:]):
        if end - start <= 0.001:
            continue
        if shots and end - start < min_shot:          # glue flickers onto the previous shot
            shots[-1] = (shots[-1][0], end)
        else:
            shots.append((start, end))
    return shots


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def shot_distance(a: Sequence[int], b: Sequence[int]) -> Optional[float]:
    """Mean per-frame hash distance between two shots, or None if not comparable."""
    if not a or not b:
        return None
    if abs(len(a) - len(b)) > max(1, round(0.3 * max(len(a), len(b)))):
        return None
    m = min(len(a), len(b))
    idx_a = [round(k * (len(a) - 1) / (m - 1)) if m > 1 else 0 for k in range(m)]
    idx_b = [round(k * (len(b) - 1) / (m - 1)) if m > 1 else 0 for k in range(m)]
    return sum(hamming(a[i], b[j]) for i, j in zip(idx_a, idx_b)) / m


def analyse(path: str, scene: float, fps: float, threshold: float, min_shot: float) -> dict:
    duration = probe_duration(path)
    shots = build_shots(scene_cuts(path, scene), duration, min_shot)
    frames = frame_hashes(path, fps)
    per_shot: List[List[int]] = [[] for _ in shots]
    for ts, h in frames:
        for i, (start, end) in enumerate(shots):
            if start <= ts < end:
                per_shot[i].append(h)
                break

    duplicates = []
    kept: List[int] = []
    for i, (start, end) in enumerate(shots):
        match = None
        for j in kept:
            d = shot_distance(per_shot[i], per_shot[j])
            if d is not None and d <= threshold:
                match = (j, d)
                break
        if match:
            duplicates.append({"shot": i, "start": round(start, 3), "end": round(end, 3),
                               "duplicate_of": match[0], "distance": round(match[1], 2)})
        else:
            kept.append(i)

    return {
        "file": path,
        "duration": round(duration, 3),
        "shots": [{"index": i, "start": round(s, 3), "end": round(e, 3),
                   "frames": len(per_shot[i])} for i, (s, e) in enumerate(shots)],
        "duplicates": duplicates,
        "kept_shots": len(kept),
        "settings": {"scene": scene, "fps": fps, "hash_threshold": threshold, "min_shot": min_shot},
    }


def render(path: str, report: dict, out_path: str) -> None:
    dup = {d["shot"] for d in report["duplicates"]}
    keep = [(s["start"], s["end"]) for s in report["shots"] if s["index"] not in dup]
    if not keep:
        raise RuntimeError("every shot was flagged as a duplicate; refusing to write an empty video")
    audio = has_audio(path)
    parts, labels = [], ""
    for k, (start, end) in enumerate(keep):
        parts.append("[0:v]trim=start=%.3f:end=%.3f,setpts=PTS-STARTPTS[v%d]" % (start, end, k))
        if audio:
            parts.append("[0:a]atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS[a%d]" % (start, end, k))
            labels += "[v%d][a%d]" % (k, k)
        else:
            labels += "[v%d]" % k
    parts.append("%sconcat=n=%d:v=1:a=%d[vout]%s" % (labels, len(keep), 1 if audio else 0,
                                                     "[aout]" if audio else ""))
    cmd = ["ffmpeg", "-y", "-hide_banner", "-v", "error", "-i", path,
           "-filter_complex", ";".join(parts), "-map", "[vout]"]
    if audio:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-movflags", "+faststart", out_path]
    run(cmd)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Find and remove repeated shots in a video.")
    p.add_argument("input", help="video file to analyse")
    p.add_argument("--scene", type=float, default=0.30, help="ffmpeg scene-change threshold (default 0.30)")
    p.add_argument("--fps", type=float, default=2.0, help="frames sampled per second (default 2)")
    p.add_argument("--threshold", type=float, default=6.0,
                   help="mean hash distance under which two shots count as the same (default 6)")
    p.add_argument("--min-shot", type=float, default=0.4, help="shots shorter than this are glued to the previous one")
    p.add_argument("--render", metavar="OUT", help="write the video with duplicate shots removed")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    args = p.parse_args(argv)

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            print("error: %s not found on PATH" % tool, file=sys.stderr)
            return 2
    if not os.path.isfile(args.input):
        print("error: no such file: %s" % args.input, file=sys.stderr)
        return 2

    report = analyse(args.input, args.scene, args.fps, args.threshold, args.min_shot)

    if args.render:
        render(args.input, report, args.render)
        report["rendered"] = args.render

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("%s: %.1fs, %d shots, %d repeated" % (args.input, report["duration"],
                                                    len(report["shots"]), len(report["duplicates"])))
        for d in report["duplicates"]:
            print("  shot %d (%.2f-%.2fs) repeats shot %d (distance %.1f)"
                  % (d["shot"], d["start"], d["end"], d["duplicate_of"], d["distance"]))
        if report.get("rendered"):
            print("  wrote %s with %d of %d shots kept" % (report["rendered"], report["kept_shots"],
                                                           len(report["shots"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
