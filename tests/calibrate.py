"""How late the screen and the sound device are, against the page's own
reckoning, in the kept captures of tests.check_recording ("keep")."""

import array
import json
import statistics
import subprocess

from recordsite import finish
from recordsite.record import HOME

for folder in sorted(HOME.glob("run-*")):
    facts = json.loads((folder / "facts.json").read_text())
    capture, speed, zero = folder / "capture.mkv", facts["speed"], facts["began"][0]
    zero -= facts["from"][0] / speed  # when media time nought would have been
    times, covered = finish.look(capture)
    first, past = finish.spans_of(times, covered)[0]
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(capture), "-vf",
         "crop=1920:200:0:440,scale=12:1:flags=area,format=gray", "-fps_mode",
         "passthrough", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    seen = {}
    for i in range(first, past):
        number = sum(1 << k for k in range(12) if raw[i * 12 + k] > 120)
        seen.setdefault(number, times[i] - zero - number / 24 / speed)
    sound = array.array("f", subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(folder / "sound.mka"), "-af",
         f"aresample=96000:async=1:first_pts=0,bandpass=f={1000 * speed}:t=h:w=800",
         "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout)
    beeps, quiet = [], -1
    for i, s in enumerate(sound):
        if abs(s) > 0.15:
            if i > quiet:
                beeps.append(i / 96000 - zero)
            quiet = i + 20000
    late = [b - round(b * speed) / speed for b in beeps]
    ms = lambda values: [round(1000 * f(values)) for f in (min, statistics.median, max)]
    print(f"{speed}x picture late {ms(list(seen.values()))} ms, sound late {ms(late)} ms")
