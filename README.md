# dupe-scene-cutter

Finds repeated shots in a video and cuts them out.

I edit long videos and kept running into the same problem: the same scene shows
up two or three times in a rough cut, and finding every repeat by hand means
scrubbing through the whole timeline. This tool does that pass for you.

## What it does

1. Splits the video into shots at scene changes (ffmpeg's scene score).
2. Samples frames from each shot and turns every frame into a small perceptual
   hash, so "the same picture" is recognised even after a re-encode.
3. Compares each shot with the shots before it and flags the repeats.
4. With `--render`, writes a new video with the repeated shots removed.

No dependencies besides Python 3 and ffmpeg. No API key needed.

## Usage

```bash
# just report the repeats
python3 dupe_scene_cutter.py myvideo.mp4

# write a cleaned copy
python3 dupe_scene_cutter.py myvideo.mp4 --render clean.mp4

# machine-readable report
python3 dupe_scene_cutter.py myvideo.mp4 --json
```

Useful flags: `--scene` (how sensitive the cut detection is, default 0.30),
`--threshold` (how close two shots must be to count as the same, default 6.0),
`--min-shot` (shots shorter than this are glued to the previous one).

Example output:

```
myvideo.mp4: 6.0s, 3 shots, 1 repeated
  shot 2 (4.00-6.00s) repeats shot 0 (distance 0.0)
  wrote clean.mp4 with 2 of 3 shots kept
```

## Optional: titles from Grok

`grok_title.py` sends a few frames to the xAI API and asks Grok for a short
title and description. It needs `XAI_API_KEY` and `XAI_MODEL`:

```bash
XAI_API_KEY=... XAI_MODEL=... python3 grok_title.py myvideo.mp4 --lang ar
```

## Tests

```bash
bash run_tests.sh
```

The test builds a video with a deliberately repeated shot, checks that the
repeat is found and removed, and checks that three different shots are not
flagged.

## License

MIT
