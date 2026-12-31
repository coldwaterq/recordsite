"""Record the fixture for real and measure what came out:
    python3 -m tests.check_recording [speed] [how many at once]"""

from __future__ import annotations

import array
import json
import math
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recordsite.record import record
from recordsite.services import SERVICES

from . import fixture


def measure(out: Path) -> dict:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf",
                          "crop=1920:200:0:440,scale=12:1:flags=area,format=gray",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    numbers = [sum(1 << k for k in range(12) if raw[i + k] > 120)
               for i in range(0, len(raw), 12)]
    pts = [float(x) for x in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
         "packet=pts_time", "-of", "csv=p=0", str(out)], capture_output=True,
        text=True, check=True).stdout.replace(",", "").split()]
    pts.sort()
    sound = array.array("f", subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(out), "-af", "bandpass=f=1000:t=h:w=600",
         "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
        capture_output=True, check=True).stdout)
    beeps, quiet_until = [], -1
    for i, s in enumerate(sound):
        if abs(s) > 0.15 and i > quiet_until:
            beeps.append(i / 48000)
        if abs(s) > 0.15:
            quiet_until = i + 24000
    when = dict(zip(reversed(numbers), reversed(pts)))
    offsets = [b - when[n] for b in beeps
               for n in [round(b) * 24] if n in when]

    def level(hz: float) -> float:
        whole = array.array("f", subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", "5.2", "-t", "0.5", "-i", str(out), "-ac", "1",
             "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=True).stdout)
        re_ = sum(s * math.cos(2 * math.pi * hz * i / 48000) for i, s in enumerate(whole))
        im = sum(s * math.sin(2 * math.pi * hz * i / 48000) for i, s in enumerate(whole))
        return 2 * math.hypot(re_, im) / len(whole)

    total = fixture.SECONDS * 24
    return {"frames": len(numbers), "distinct": len(set(numbers) & set(range(total))),
            "of": total, "in_order": all(b >= a for a, b in zip(numbers, numbers[1:])),
            "repeats": sum(a == b for a, b in zip(numbers, numbers[1:])),
            "beeps": len(beeps),
            "sound_late_ms": [round(1000 * f(offsets)) for f in (min, max)] if offsets else None,
            "level_14khz": round(level(14000), 3)}


def main() -> None:
    speed = float(sys.argv[1]) if len(sys.argv) > 1 else 2
    many = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        fixture.make(folder)
        url = fixture.serve(folder)
        began = time.time()
        with ThreadPoolExecutor(many) as pool:
            done = list(pool.map(lambda n: record(
                url, folder / f"out{n}.mp4", SERVICES["test"], speed=speed,
                keep="keep" in sys.argv), range(many)))
        print(f"wall time {time.time() - began:.0f}s for {many} x {fixture.SECONDS}s")
        for n, result in enumerate(done):
            print(json.dumps(result))
            print(json.dumps(measure(folder / f"out{n}.mp4")))
        print((folder / "out0.en.srt").read_text())


if __name__ == "__main__":
    main()
