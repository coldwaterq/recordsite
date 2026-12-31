"""One recording: its own screen, sound device and browser, so several can
run side by side."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import RecordError, finish
from .browser import Browser
from .services import Service

HOME = Path.home() / ".recordsite"
SIZE = (1920, 1080)
#: How far the captured sound trails the picture, in capture seconds: ahead,
#: as Chrome allows for more delay than the virtual device has. Measured with
#: tests/calibrate.py: 30 to 55 ms.
SOUND_DELAY = -0.05
# Never "*.log": Chrome keeps the newest of a site's saved data, sign-ins
# among it, in files named so.
_NOT_COPIED = shutil.ignore_patterns(
    "Singleton*", "Cache", "Code Cache", "GPUCache", "DawnCache",
    "Crashpad", "ShaderCache", "GrShaderCache", "GraphiteDawnCache")


def profile_of(service: Service) -> Path:
    return HOME / "profiles" / service.name


def gpu_env(env: dict | None = None) -> dict:
    env = dict(env or os.environ)
    env["LD_LIBRARY_PATH"] = "/usr/lib/wsl/lib:" + env.get("LD_LIBRARY_PATH", "")
    return env


def has_nvenc() -> bool:
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=640x360:d=0.1",
         "-c:v", "h264_nvenc", "-f", "null", "-"], env=gpu_env(),
        capture_output=True).returncode == 0


def encoder() -> list[str]:
    """What the finished episode is encoded with."""
    if has_nvenc():
        return ["-c:v", "hevc_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "24",
                "-b:v", "0", "-tag:v", "hvc1"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "19"]


class Stage:
    """A private X screen and sound device, gone when the recording is."""

    def __init__(self, folder: Path):
        self.folder, self.children = folder, []
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("WAYLAND_DISPLAY", "DISPLAY", "PULSE_SERVER")}
        try:
            r, w = os.pipe()
            self._start(["Xvfb", "-displayfd", str(w), "-screen", "0",
                         f"{SIZE[0]}x{SIZE[1]}x24", "-nolisten", "tcp",
                         # WSL mounts /tmp/.X11-unix read-only, so the screen
                         # is reached by an abstract socket instead.
                         "-nolisten", "unix", "-listen", "local", "-nocursor"],
                        pass_fds=(w,))
            os.close(w)
            with os.fdopen(r) as answer:
                number = answer.readline().strip()
            if not number:
                raise RecordError("the virtual screen did not start")
            self.env["DISPLAY"] = f":{number}"
            run = folder / "pulse"
            run.mkdir(mode=0o700)
            self.env["PULSE_RUNTIME_PATH"] = str(run)
            self.env["PULSE_SERVER"] = f"unix:{run}/native"
            rate = finish.SOUND_RATE
            # Chrome plays at the default rate; twice 48 kHz keeps the whole
            # range of sound when it is played at double speed.
            (run / "daemon.conf").write_text(
                f"default-sample-rate = {rate}\nalternate-sample-rate = {rate}\n"
                "default-sample-format = float32le\nresample-method = soxr-vhq\n")
            self.env["PULSE_CONFIG"] = str(run / "daemon.conf")
            self._start(["pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1",
                         "--use-pid-file=no", f"--load=module-native-protocol-unix socket={run}/native",
                         "--load=module-null-sink sink_name=rec format=float32le "
                         f"rate={rate} channels=2"])
            for _ in range(50):
                if subprocess.run(["pactl", "info"], env=self.env,
                                  capture_output=True).returncode == 0:
                    break
                time.sleep(0.1)
            else:
                raise RecordError("the virtual sound device did not start")
        except BaseException:
            self.close()
            raise

    def _start(self, args, log="", **more):
        log = open(self.folder / f"{log or args[0]}.log", "wb")
        child = subprocess.Popen(args, env=self.env, stdout=log, stderr=log, **more)
        self.children.append(child)
        return child

    def capture(self, picture: Path, sound: Path) -> list[subprocess.Popen]:
        """Start both captures. They are two processes because one ffmpeg
        holds each input back for the other, and falls behind the screen.
        Both stamp by the wall clock; -copyts keeps those stamps and the same
        moment is taken off each, so the two files stay lined up."""
        self.zero = time.time()
        zero = f"PTS-{self.zero:.6f}/TB"
        quiet = ["ffmpeg", "-y", "-v", "warning", "-copyts"]
        return [
            self._start(
                [*quiet, "-progress", str(self.folder / "progress"),
                 "-stats_period", "0.25", "-probesize", "32", "-analyzeduration", "0",
                 "-thread_queue_size", "90", "-f", "x11grab", "-draw_mouse", "0",
                 "-framerate", str(finish.CAPTURE_FPS),
                 "-video_size", f"{SIZE[0]}x{SIZE[1]}", "-i", self.env["DISPLAY"], "-vf",
                 # Only pictures that changed are kept (and one each half
                 # second when nothing does, so progress still shows).
                 f"mpdecimate=hi=0:lo=0:frac=0:max=30,setpts={zero},"
                 "scale=out_color_matrix=bt709:out_range=tv:threads=4,"
                 "format=yuv420p", "-fps_mode", "passthrough",
                 "-enc_time_base:v", "1/1000", "-c:v", "libx264", "-preset", "ultrafast",
                 "-tune", "zerolatency",
                 "-crf", "12", *finish.COLOURS, str(picture)],
                stdin=subprocess.DEVNULL, log="picture"),
            self._start(
                [*quiet, "-thread_queue_size", "4096", "-f", "pulse",
                 "-sample_rate", str(finish.SOUND_RATE), "-channels", "2",
                 "-fragment_size", "15360", "-i", "rec.monitor",
                 "-af", f"asetpts={zero}", "-c:a", "pcm_f32le", str(sound)],
                stdin=subprocess.DEVNULL, log="sound")]

    def written(self) -> float:
        """How many seconds of the capture are safely encoded."""
        try:
            with open(self.folder / "progress", "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 2000))
                times = re.findall(rb"out_time_us=(\d+)", f.read())
            return int(times[-1]) / 1e6 if times else 0.0
        except OSError:
            return 0.0

    def close(self) -> None:
        for child in reversed(self.children):
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(5)
                except subprocess.TimeoutExpired:
                    child.kill()


def sweep() -> None:
    """Take away copied sign-ins that killed runs left behind."""
    for folder in HOME.glob("run-*"):
        pid = folder.name.split("-")[1]
        if not Path("/proc", pid).exists():
            shutil.rmtree(folder / "profile", ignore_errors=True)


def wait_for_video(browser: Browser, service: Service, seconds: float = 60) -> dict:
    script = (Path(__file__).with_name("page.js")).read_text()
    began, facts, trouble, where = time.time(), None, "", ""
    while time.time() - began < seconds:
        time.sleep(0.5)
        try:
            where = browser.js("location.href")
            if re.search(service.signed_out, where):
                raise SignedOut(f"{service.name} is signed out: run `login {service.name}`")
            browser.js(f"({script})({json.dumps(service.captions)})")
            facts = browser.js("window.__rec.facts()")
        except SignedOut:
            raise
        except RecordError as exc:
            trouble = f": {exc}"
            continue  # perhaps between pages
        trouble = ""
        if facts:
            return facts
    if where and not re.match(service.links, where):
        raise SignedOut(f"{service.name} left the player for {where}: it is signed out "
                        f"(run `login {service.name}`) or the link does not play here")
    raise RecordError(f"no video started on {where or 'the page'}{trouble}")


class SignedOut(RecordError):
    pass


def record(url: str, out: Path, service: Service, *, speed: float = 1.5,
           length: float | None = None, keep: bool = False,
           say: Callable[[str], None] = print) -> dict:
    if out.exists():
        raise RecordError(f"{out} already exists")
    out.parent.mkdir(parents=True, exist_ok=True)
    HOME.mkdir(mode=0o700, exist_ok=True)
    sweep()
    folder = Path(tempfile.mkdtemp(prefix=f"run-{os.getpid()}-", dir=HOME))
    stage = browser = None
    try:
        # Chrome allows one browser per profile, so each run has a copy.
        profile = folder / "profile"
        if profile_of(service).exists():
            shutil.copytree(profile_of(service), profile, ignore=_NOT_COPIED)
        stage = Stage(folder)
        final = encoder()
        browser = Browser(profile, stage.env, size=SIZE, log=folder / "chrome.log")
        browser.go(url)
        wait_for_video(browser, service)
        # Give the player time to climb to its best picture.
        best, since = 0, time.time()
        began = time.time()
        while time.time() - since < 6 and time.time() - began < 45:
            facts = browser.js("window.__rec.facts()") or {}
            if facts.get("height", 0) > best:
                best, since = facts["height"], time.time()
            time.sleep(0.5)
        captioned = service.subtitles(browser) if service.subtitles else None
        total = service.to_start(browser) if service.to_start else None
        facts = browser.js(f"window.__rec.prepare({json.dumps(total is not None)})",
                           timeout=40)
        # A length read off the timeline is in whole seconds.
        until = length or (total - 0.5 if total else None)
        total = total or facts["duration"]
        say(f"{out.stem}: {facts['width']}x{facts['height']}, "
            f"{total / 60:.0f} min, playing at {speed:g}x")
        capture = folder / "capture.mkv"
        capturing = time.time()
        sound = folder / "sound.mka"
        captures = stage.capture(capture, sound)

        def gone() -> bool:
            return any(child.poll() is not None for child in captures)

        # The encoder takes a moment to open; nothing is played until it is level
        # with the screen.
        while time.time() - capturing - stage.written() > 1.7 or stage.written() < 1:
            if time.time() - capturing > 45 or gone():
                raise RecordError("the capture cannot keep up: record fewer at once")
            time.sleep(0.1)
        browser.js(f"window.__rec.start({speed}, {until or 'null'})", gesture=True)
        moved, last, heights = time.time(), None, set()
        while True:
            time.sleep(1)
            facts = browser.js("window.__rec.facts()")
            heights.add(facts["height"])
            if facts["done"]:
                break
            if gone():
                raise RecordError("the capture stopped: see picture.log and sound.log")
            if facts["last"] != last:
                moved, last = time.time(), facts["last"]
            elif time.time() - moved > 60:
                raise RecordError(f"playback stood still for a minute at {last}s")
        cues = browser.js("window.__rec.cues")
        fps = browser.js("window.__rec.fps()")
        stretches = browser.js("window.__rec.stretches()")
        began = [s["wall"] - stage.zero for s in stretches]
        # Under load the encoder trails the screen, and stopping it throws away
        # what it has not reached: wait for it to pass the closing marker.
        ended = time.time() - capturing + 0.2
        lag = max(0.0, ended - stage.written())
        while stage.written() < ended and not gone():
            if time.time() - capturing > ended + 120:
                raise RecordError("the encoder never caught up with the screen")
            time.sleep(0.25)
        (folder / "facts.json").write_text(json.dumps(
            {"began": began, "from": [s["from"] for s in stretches], "fps": fps, "cues": cues, "speed": speed}))
        browser.close()
        for child in captures:
            child.send_signal(signal.SIGINT)
        for child in captures:
            child.wait(60)
        for part in (capture, sound):
            finish.check_length(part, time.time() - capturing)
        played = facts["last"] - facts["first"]
        if not length and played < total * 0.97:
            raise RecordError(f"only {played:.0f}s of {total:.0f}s played "
                              f"({facts['done']})")
        pieces = finish.build(capture, sound, out, speed=speed, source_fps=fps, cues=cues, began=began,
                             encoder=final, sound_delay=SOUND_DELAY, env=gpu_env())
        return {"file": str(out), "seconds": played, "source_heights": sorted(heights),
                "source_fps": round(fps, 3), "stalls": facts["stalls"],
                "dropped_frames": facts["dropped"],
                "subtitles": len(cues), "captions_offered": captioned,
                "pieces": pieces, "encoder": final[1], "encoder_lag": round(lag, 1), "ended": facts["done"]}
    except BaseException:
        keep = keep or (folder / "capture.mkv").exists()
        raise
    finally:
        if browser:
            browser.close()
        if stage:
            stage.close()
        # The copied sign-in never outlives the run, even when the rest is kept.
        shutil.rmtree(folder / "profile", ignore_errors=True)
        if keep:
            say(f"kept for a look: {folder}")
        else:
            shutil.rmtree(folder, ignore_errors=True)
