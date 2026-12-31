from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import RecordError
from .browser import Browser
from .record import HOME, profile_of, record
from .services import SERVICES, service_for


def main() -> int:
    parser = argparse.ArgumentParser(prog="recordsite")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="open a window to sign in to a service")
    login.add_argument("service", choices=sorted(set(SERVICES) - {"test"}))
    rec = commands.add_parser("record", help="record links, several at once")
    rec.add_argument("items", nargs="+", metavar="FILE.mp4=LINK")
    rec.add_argument("--speed", type=float, default=1.5, choices=(1, 1.5, 2),
                     help="playing speed; sound is kept to 24, 16 or 12 kHz")
    rec.add_argument("--at-once", type=int, default=1, choices=(1, 2, 3),
                     help="four lose pictures on a 20-thread machine")
    rec.add_argument("--length", type=float, help="only the first LENGTH seconds")
    rec.add_argument("--keep", action="store_true", help="keep the raw capture")
    args = parser.parse_args()

    if args.command == "login":
        service = SERVICES[args.service]
        profile_of(service).mkdir(parents=True, exist_ok=True, mode=0o700)
        HOME.chmod(0o700)
        browser = Browser(profile_of(service), dict(os.environ), kiosk=False,
                          size=(1280, 900))
        browser.go(service.home)
        print("Sign in, play something with subtitles turned on, then close the window.")
        browser.process.wait()
        return 0

    jobs = []
    for item in args.items:
        name, _, url = item.partition("=")
        service = service_for(url)
        if not name.endswith(".mp4") or not service:
            parser.error(f"not FILE.mp4=LINK for a known service: {item}")
        jobs.append((url, Path(name), service))

    def one(job) -> bool:
        try:
            print(json.dumps(record(*job, speed=args.speed, length=args.length,
                                    keep=args.keep)), flush=True)
            return True
        except RecordError as exc:
            print(f"{job[1].stem}: failed: {exc}", file=sys.stderr, flush=True)
            return False

    with ThreadPoolExecutor(args.at_once) as pool:
        return 0 if all(list(pool.map(one, jobs))) else 1


if __name__ == "__main__":
    sys.exit(main())
