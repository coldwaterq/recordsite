"""Turn a capture into the episode: cut, slowed to normal speed, subtitled."""

from __future__ import annotations

import subprocess
from fractions import Fraction
from pathlib import Path

from . import RecordError

CAPTURE_FPS = 60
SOUND_RATE = 96000
COLOURS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc",
           "bt709", "-color_range", "tv"]


def check_length(capture: Path, took: float) -> None:
    """Bad timestamps would have the later steps fill years of nothing."""
    said = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
         "csv=p=0", str(capture)], capture_output=True, text=True).stdout.strip()
    try:
        length = float(said)
    except ValueError:
        raise RecordError("the capture has no length") from None
    if not took * 0.8 - 5 < length < took + 5:
        raise RecordError(f"the capture says it is {length:.0f}s long, "
                          f"but it took {took:.0f}s")


def look(capture: Path) -> tuple[list[float], list[bool]]:
    """Each captured picture's time, and whether the magenta sheet is on it."""
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(capture), "-an", "-vf",
         "scale=4:4:flags=area,format=rgb24", "-fps_mode", "passthrough",
         "-f", "rawvideo", "-"], capture_output=True)
    said = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "packet=pts_time", "-of",
         "csv=p=0", str(capture)], capture_output=True, text=True)
    if done.returncode or said.returncode:
        raise RecordError("the capture cannot be read: "
                          + (done.stderr.decode() + said.stderr)[-400:])
    times = [float(line.strip(",")) for line in said.stdout.split()]
    covered = [_covered(done.stdout[i:i + 48])
               for i in range(0, len(done.stdout), 48)]
    if len(times) != len(covered):
        raise RecordError(f"the capture has {len(covered)} pictures "
                          f"but {len(times)} times")
    return times, covered


def _covered(frame: bytes) -> bool:
    return all(frame[i] > 200 and frame[i + 1] < 60 and frame[i + 2] > 200
               for i in range(0, len(frame), 3))


def spans_of(times: list[float], covered: list[bool]) -> list[tuple[int, int]]:
    """Uncovered runs between the first covered picture and the last, as
    [first, past the last) picture numbers."""
    if True not in covered:
        raise RecordError("the capture never shows the start marker")
    spans, began = [], None
    for i in range(covered.index(True), len(covered)):
        if not covered[i] and began is None:
            began = i
        elif covered[i] and began is not None:
            spans.append((began, i))
            began = None
    if not spans:
        raise RecordError("the capture holds no playing video")
    return spans


def film_rate(measured: float) -> Fraction:
    rates = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001),
             Fraction(30), Fraction(50), Fraction(60000, 1001), Fraction(60)]
    return min(rates, key=lambda r: abs(float(r) - measured))


def plan(changes: list[float], start: float, slots: int, step: float) -> list[int]:
    """Which picture goes in each slot of a stretch: `changes` is when each
    picture appeared, and slot n is due at `start + n * step`.

    The browser shows pictures a little late, by an amount that wanders under
    load, so the usual lateness is followed as it goes: each picture gets one
    slot, a picture that is held keeps its slots, and only when two are
    overdue is one skipped."""
    # Measured: 5 ms, and up to a sixtieth of a second for the next capture.
    least = min(0.012, 0.4 * step)
    chosen, at, usual = [], 0, least
    behind = 0.0  # how far the chosen pictures run ahead of their slots
    for n in range(slots):
        due = start + n * step
        if n and at + 1 < len(changes) and changes[at + 1] <= due + usual + 0.5 * step:
            at += 1
            while at + 1 < len(changes) and changes[at + 1] <= due - 0.75 * step:
                at += 1
            # A picture after a long hold says nothing of lateness.
            if changes[at] - changes[at - 1] < 1.8 * step:
                late = changes[at] - due
                behind += 0.15 * (late - behind)
                usual += 0.2 * (min(max(late, least), 2 * step) - usual)
                if behind < -0.25 * step and at + 1 < len(changes) \
                        and changes[at + 1] <= due + 0.5 * step:
                    # A slot late ever since some repeat: pass one picture
                    # over, or the picture trails the sound from here on.
                    at += 1
                    behind = 0.0
        chosen.append(at)
    return chosen


#: Where the episode begins in the retimed capture; what comes before the
#: first picture is stacked up ahead of it.
_LEAD = 30.0


def starts_of(first_seen: list[float], began: list[float]) -> list[float]:
    """When each stretch truly began: the page's own reckoning where it has
    one near the first picture seen, which can itself be shown late."""
    out = []
    for seen in first_seen:
        near = min(began, key=lambda t: abs(t - seen), default=seen)
        out.append(near if abs(near - seen) < 0.4 else seen)
    return out


def retime(times: list[float], spans, starts: list[float], fps: Fraction, speed: float) -> tuple[list[float], int]:
    """New times for every captured picture, and how many slots they fill.
    A chosen picture lands late in its slot and an unwanted one before it, so
    that taking the last picture of each slot takes the chosen one."""
    step = 1 / (float(fps) * speed)
    slot_of: dict[int, int] = {}
    slots = 0
    for (first, past), start in zip(spans, starts):
        count = max(1, round((times[past] - start) / step))
        for n, i in enumerate(plan(times[first:past], start, count, step)):
            slot_of.setdefault(first + i, slots + n)
        slots += count
    out, last = [], -0.001
    for i in range(len(times)):
        if i in slot_of:
            wanted = _LEAD + (slot_of[i] + 0.7) / float(fps)
            last = max(last + 0.001, wanted)
        elif i >= spans[-1][1]:
            last = max(last + 0.001, _LEAD + (slots + 1) / float(fps))
        else:
            last += 0.001
        out.append(last)
    return out, slots


def srt(cues: list[dict]) -> str:
    def stamp(t: float) -> str:
        ms = round(max(t, 0) * 1000)
        return (f"{ms // 3600000:02}:{ms // 60000 % 60:02}:"
                f"{ms // 1000 % 60:02},{ms % 1000:03}")
    out = [c for c in cues if c.get("end") and c["end"] > c["start"]]
    return "".join(f"{n}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n\n"
                   for n, c in enumerate(out, 1))


def build(capture: Path, sound: Path, out: Path, *, speed: float,
          source_fps: float, encoder: list[str], cues: list[dict],
          began: list[float] = (), sound_delay: float = 0.0, env: dict | None = None) -> int:
    """Make the episode; how many pieces it was cut into comes back."""
    times, covered = look(capture)
    spans = spans_of(times, covered)
    fps = film_rate(source_fps)
    starts = starts_of([times[first] for first, _ in spans], began)
    stamps, slots = retime(times, spans, starts, fps, speed)
    listed = capture.with_name("times.txt")
    listed.write_text("# timestamp format v2\n"
                      + "".join(f"{t * 1000:.3f}\n" for t in stamps))
    retimed = capture.with_name("retimed.mkv")
    done = subprocess.run(["mkvmerge", "-q", "-o", str(retimed), "--timestamps",
                           f"0:{listed}", str(capture)], capture_output=True)
    if done.returncode > 1:
        raise RecordError("the capture could not be retimed: "
                          + done.stdout.decode()[-400:])
    parts = [f"[0:v]fps={fps}:round=down:start_time={_LEAD:g},"
             f"trim=end_frame={slots},setpts=PTS-STARTPTS[vout]"]
    for n, (first, past) in enumerate(spans):
        a, b = max(0, starts[n] + sound_delay), times[past] + sound_delay
        parts.append(f"[1:a]aresample={SOUND_RATE}:async=1:first_pts=0,"
                     f"atrim={a:.6f}:{b:.6f},asetpts=PTS-STARTPTS[a{n}]")
    # Sound played fast without pitch correction only runs quicker, so
    # relabelling its sample rate undoes it exactly.
    parts.append("".join(f"[a{n}]" for n in range(len(spans)))
                 + f"concat=n={len(spans)}:v=0:a=1,"
                 f"asetrate={SOUND_RATE / speed:.0f},aresample=48000[aout]")
    partial = out.with_name(out.stem + ".part.mp4")
    done = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(retimed), "-i", str(sound),
         "-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "[aout]",
         *encoder, *COLOURS, "-c:a", "aac", "-b:a", "192k",
         "-movflags", "+faststart", str(partial)], capture_output=True, env=env)
    if done.returncode:
        raise RecordError("the episode could not be built: " + done.stderr.decode()[-600:])
    text = srt(cues)
    if text:
        out.with_suffix(".en.srt").write_text(text, encoding="utf-8")
    partial.replace(out)
    return len(spans)
