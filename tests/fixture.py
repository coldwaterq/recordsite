"""An unprotected page to record: every frame carries its own number as black
and white blocks, each second beeps, and captions are drawn as page text."""

from __future__ import annotations

import functools
import http.server
import os
import re
import subprocess
import threading
import time
from pathlib import Path

SECONDS = int(os.environ.get("FIXTURE_SECONDS", 14))
#: Seconds the server holds back the second half of the video, once.
STALL = float(os.environ.get("FIXTURE_STALL", 0))
CAPTIONS = [(1.0, 3.0, "First line"), (4.5, 6.25, "Second line\nin two rows"),
            (10.0, 12.0, "Café – last one")]
PAGE = """<!doctype html><title>Fixture</title><body style="background:#444">
<div style="transform:scale(.5);overflow:hidden"><video src="v.mp4" autoplay></video>
<div class="caption" style="font-size:80px;color:yellow"></div></div>
<h1 style="position:fixed;top:0;z-index:2147483647;color:red">CONTROLS CONTROLS</h1>
<script>const c=%s,v=document.querySelector('video'),d=document.querySelector('.caption');
setInterval(()=>{const x=c.find(q=>v.currentTime>=q[0]&&v.currentTime<q[1]);
const t=x?x[2]:'';if(d.innerText!==t)d.innerText=t},10)</script>"""


def make(folder: Path) -> None:
    import json
    # 12 blocks across the middle, block k lit when bit k of the frame number is.
    bits = "+".join(f"between(X,{k * 160},{k * 160 + 159})*mod(floor(N/{2 ** k}),2)"
                    for k in range(12))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"color=black:s=1920x12:r=24:d={SECONDS},format=gray,geq=lum='235*({bits})',"
         "scale=1920:400:flags=neighbor,pad=1920:1080:0:340:gray,setsar=1,format=yuv420p",
         "-f", "lavfi", "-i",
         # A beep at each second, over a steady 14 kHz tone to test the top end.
         "aevalsrc='0.5*sin(2*PI*1000*t)*lt(mod(t,1),0.05)+0.1*sin(2*PI*14000*t)"
         f"':s=48000:d={SECONDS}", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "16", "-g", "48", "-c:a", "aac", "-b:a", "256k", "-ac", "2",
         str(folder / "v.mp4")], check=True)
    (folder / "index.html").write_text(PAGE % json.dumps(CAPTIONS), encoding="utf-8")


class Quiet(http.server.SimpleHTTPRequestHandler):
    """Serves ranges, which seeking a video needs."""

    held_until = 0.0

    def log_message(self, *args):
        pass

    def do_GET(self):
        wanted = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        path = Path(self.translate_path(self.path))
        if not wanted or not path.is_file():
            return super().do_GET()
        size = path.stat().st_size
        a = int(wanted[1])
        b = min(int(wanted[2] or size - 1), size - 1)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.send_header("Content-Length", str(b - a + 1))
        self.end_headers()
        with open(path, "rb") as f:
            try:
                if STALL and a < size // 2 <= b:
                    f.seek(a)
                    self.wfile.write(f.read(size // 2 - a))
                    self.wfile.flush()
                    a = size // 2
                    time.sleep(max(0, Quiet.held_until - time.time()))
                f.seek(a)
                self.wfile.write(f.read(b - a + 1))
            except OSError:
                pass


def serve(folder: Path) -> str:
    Quiet.held_until = time.time() + STALL
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/index.html"
