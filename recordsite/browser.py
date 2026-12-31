"""Chrome, driven over its debugging pipe.

A pipe and not a port: nothing else on the machine can reach the signed-in
browser through it.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import subprocess
import threading
from pathlib import Path

from . import RecordError


class Browser:
    def __init__(self, profile: Path, env: dict, *, size=(1920, 1080),
                 kiosk: bool = True, log: Path | None = None):
        to_chrome_r, self._w = os.pipe()
        self._r, from_chrome_w = os.pipe()
        args = ["google-chrome", f"--user-data-dir={profile}",
                "--remote-debugging-pipe", "--no-first-run",
                "--no-default-browser-check", "--password-store=basic",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-session-crashed-bubble", "--hide-crash-restore-bubble",
                "--disable-background-timer-throttling",
                f"--window-size={size[0]},{size[1]}", "--window-position=0,0"]
        if kiosk:
            args += ["--kiosk", "--hide-scrollbars"]
        args.append("about:blank")

        # Chrome reads commands on descriptor 3 and answers on 4.
        # The pipe ends must not themselves be 3 or 4 when the shim moves them.
        to_chrome_r, from_chrome_w = self._lift(to_chrome_r), self._lift(from_chrome_w)
        shim = ["bash", "-c",
                f'exec 3<&{to_chrome_r} 4>&{from_chrome_w} '
                f'{to_chrome_r}<&- {from_chrome_w}>&-; exec "$@"', "chrome"]
        out = open(log, "wb") if log else subprocess.DEVNULL
        self.process = subprocess.Popen(
            shim + args, env=env, pass_fds=(to_chrome_r, from_chrome_w),
            stdout=out, stderr=out)
        os.close(to_chrome_r)
        os.close(from_chrome_w)
        self._ids = itertools.count(1)
        self._answers: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self.session: str | None = None
        threading.Thread(target=self._read, daemon=True).start()
        pages = [t for t in self.call("Target.getTargets")["targetInfos"]
                 if t["type"] == "page"]
        target = pages[0]["targetId"] if pages else self.call(
            "Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=target,
                                 flatten=True)["sessionId"]
        self.call("Page.enable")

    @staticmethod
    def _lift(fd: int) -> int:
        import fcntl
        high = fcntl.fcntl(fd, fcntl.F_DUPFD, 20)
        os.close(fd)
        return high

    def _read(self) -> None:
        held = b""
        while True:
            try:
                chunk = os.read(self._r, 1 << 20)
            except OSError:
                chunk = b""
            if not chunk:
                with self._lock:
                    waiting = list(self._answers.values())
                for box in waiting:
                    box.put({"error": {"message": "the browser closed"}})
                return
            *whole, held = (held + chunk).split(b"\0")
            for raw in whole:
                message = json.loads(raw)
                with self._lock:
                    box = self._answers.pop(message.get("id"), None)
                if box:
                    box.put(message)

    def call(self, method: str, timeout: float = 30, **params) -> dict:
        number = next(self._ids)
        message = {"id": number, "method": method, "params": params}
        if self.session:
            message["sessionId"] = self.session
        box: queue.Queue = queue.Queue()
        with self._lock:
            self._answers[number] = box
        try:
            data = json.dumps(message).encode() + b"\0"
            while data:
                data = data[os.write(self._w, data):]
            answer = box.get(timeout=timeout)
        except (OSError, TypeError, queue.Empty) as exc:
            raise RecordError(f"the browser did not answer {method}") from exc
        if "error" in answer:
            raise RecordError(f"{method}: {answer['error']['message']}")
        return answer["result"]

    def js(self, expression: str, timeout: float = 30, gesture: bool = False):
        answer = self.call("Runtime.evaluate", timeout=timeout,
                           expression=expression, awaitPromise=True,
                           returnByValue=True, userGesture=gesture)
        if "exceptionDetails" in answer:
            details = answer["exceptionDetails"]
            raise RecordError("page: " + str(
                details.get("exception", {}).get("description")
                or details.get("text")))
        return answer["result"].get("value")

    def go(self, url: str) -> None:
        answer = self.call("Page.navigate", url=url, timeout=60)
        if answer.get("errorText"):
            raise RecordError(f"could not open the page: {answer['errorText']}")

    def close(self) -> None:
        if self.process.poll() is None:
            try:
                self.session = None
                self.call("Browser.close", timeout=5)
            except RecordError:
                pass
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if self._w is not None:
            os.close(self._w)
            self._w = None
