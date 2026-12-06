#!/usr/bin/env python3
"""Optional extra: ask Grok (xAI API) for a short title and description of a video.

It sends a few frames from the video to the xAI chat completions endpoint and
prints what comes back. Needs two environment variables:

    XAI_API_KEY   your xAI API key (console.x.ai)
    XAI_MODEL     the model name shown in your xAI console

Usage:  python3 grok_title.py video.mp4 [--frames 3] [--lang ar]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

API = "https://api.x.ai/v1/chat/completions"


def grab_frames(video: str, count: int, workdir: str):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", video],
        capture_output=True, text=True, check=True)
    duration = float(probe.stdout.strip())
    frames = []
    for i in range(count):
        ts = duration * (i + 0.5) / count
        path = os.path.join(workdir, "f%d.jpg" % i)
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", "%.2f" % ts, "-i", video,
             "-frames:v", "1", "-vf", "scale=640:-2", path],
            check=True)
        with open(path, "rb") as fh:
            frames.append(base64.b64encode(fh.read()).decode())
    return frames


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--frames", type=int, default=3)
    ap.add_argument("--lang", default="ar", help="language for the answer (default ar)")
    ap.add_argument("--model", default=os.environ.get("XAI_MODEL", ""))
    args = ap.parse_args()

    key = os.environ.get("XAI_API_KEY", "")
    if not key:
        print("error: set XAI_API_KEY first (get one at console.x.ai)", file=sys.stderr)
        return 2
    if not args.model:
        print("error: set XAI_MODEL to the model name listed in your xAI console", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory() as workdir:
        frames = grab_frames(args.video, args.frames, workdir)

    content = [{"type": "text",
                "text": "Look at these frames from a video and answer in %s: one short title, "
                        "then one sentence describing what happens." % args.lang}]
    for f in frames:
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + f, "detail": "low"}})

    body = json.dumps({"model": args.model, "temperature": 0.4,
                       "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(API, data=body, headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as exc:
        print("xAI API error %s: %s" % (exc.code, exc.read().decode("utf-8", "replace")[:500]),
              file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print("network error: %s" % exc, file=sys.stderr)
        return 1

    print(data["choices"][0]["message"]["content"].strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
