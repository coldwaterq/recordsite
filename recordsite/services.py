"""What differs between sites: where its pages are, and its captions."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from . import disneyplus


@dataclass(frozen=True)
class Service:
    name: str
    home: str
    links: str                       # what a playable link looks like
    signed_out: str = r"$^"          # where it sends a signed-out browser
    captions: tuple[str, ...] = field(default=())  # tried in this order
    # For a player whose video element cannot be asked: turn subtitles on
    # (False when there are none), and go to the start, giving the length.
    subtitles: Callable | None = None
    to_start: Callable | None = None


SERVICES = {s.name: s for s in (
    Service("disneyplus", "https://www.disneyplus.com/",
            r"https://www\.disneyplus\.com/(?:[a-z]{2}-[a-z]{2}/)?(?:play|video)/[\w-]+",
            r"/(?:login|identity|welcome|sign-?up)",
            (".hive-subtitle-renderer-cue-window",),
            disneyplus.choose_subtitles, disneyplus.to_start),
    # The recorder's own test page.
    Service("test", "http://127.0.0.1/", r"http://127\.0\.0\.1:\d+/.*",
            captions=(".caption",)),
)}


def service_for(url: str) -> Service | None:
    return next((s for s in SERVICES.values() if re.match(s.links, url)), None)
