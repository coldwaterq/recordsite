# recordsite

Records a web player by playing it in Chrome on a virtual screen and capturing
the picture and sound, then saves the captions the page showed as subtitles.

It plays pages the way a viewer does. It does not decrypt anything, and it does
not work around a service's resolution limits or blocked capture: you get what
the site gives this browser. The finished file is always 1920x1080, but if the
site sent 720p it is enlarged 720p. `source_heights` in the result says which.

Disney+ sent this browser 854x480 for both titles tried on 2026-12-31, one of
them an HD series, so its recordings are enlarged 480p.

Know your local copyright law and the service's terms before using this; most
services' terms forbid recording.

## Set up (Windows, WSL 2)

    wsl --install Ubuntu-24.04 --name recordsite --no-launch
    wsl -d recordsite -u root -- bash env/setup.sh

Then sign in, once for each service. A Chrome window opens; sign in, pick a
profile and close the window. The recorder turns English subtitles on itself,
in that profile:

    wsl -d recordsite -u recorder -- python3 -m recordsite login disneyplus

The sign-in is kept in `/home/recorder/.recordsite`, readable by that account
only. A recording works on a copy, which is deleted when it ends.

## Record

    wsl -d recordsite -u recorder -- python3 -m recordsite record --at-once 2 \
        "Show - S01E01.mp4=https://www.disneyplus.com/play/..." \
        "Show - S01E02.mp4=https://www.disneyplus.com/play/..."

`--length 60` records only the first minute, for a trial. Subtitles land beside
the video as `.en.srt`; the name assumes the captions chosen are English.

## Speed

A video is played fast and slowed down afterwards. Chrome speeds sound up at
48 kHz, so playing fast costs the highest sounds:

| `--speed` | Sound kept up to |
|---|---|
| 1 | 24 kHz |
| 1.5 (default) | 16 kHz |
| 2 | 12 kHz: fine for speech, dull for music |

With `--at-once 2` at 1.5x that is three hours of video an hour. Three at once
loses a few more pictures, four a quarter of them (20-thread machine). The
service's own limit on streams at once also counts.

## How it works

- `browser.py` drives Chrome over a pipe, so no debugging port is open.
- `page.js` puts the video above the player's controls and captions, reads the
  captions as they appear, and covers the screen in magenta whenever the video
  is not moving, which marks buffering for cutting out.
- `record.py` gives each recording its own screen, sound device and browser.
- `finish.py` cuts, gives every picture its slot, restores the speed and encodes.
- `services.py` is what differs between sites. Disney+ is the only one so far;
  `disneyplus.py` works its player's subtitle menu and timeline.

## Tests

    python -m unittest tests.test_finish
    wsl -d recordsite -u recorder -- python3 -m tests.check_recording 1.5 2

The second records a local page (speed, how many at once) and measures frames,
sound offset and captions. `tests/calibrate.py` measures the fixed delays.
