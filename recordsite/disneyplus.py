"""Getting Disney+'s player ready, through its own controls.

Its video element runs on a clock of its own and gives no length, and seeks
set on it are undone, so the start and the length come from the timeline the
viewer sees. The controls are only there while the mouse moves."""

from __future__ import annotations

import time

from . import RecordError

_TOOLS = """(() => {
  const deep = (root, out = []) => {
    for (const el of root.querySelectorAll('*')) {
      out.push(el);
      if (el.shadowRoot) deep(el.shadowRoot, out);
    }
    return out;
  };
  window.__dp = {
    // The middle of the first shown element that passes, brought into view.
    at: test => {
      for (const el of deep(document).filter(test)) {
        if (!el.getBoundingClientRect().width) continue;
        el.scrollIntoView({block: 'nearest'});
        const r = el.getBoundingClientRect();
        return {x: r.x + r.width / 2, y: r.y + r.height / 2, left: r.x,
                checked: el.getAttribute('aria-checked'),
                label: el.getAttribute('aria-label'),
                now: +el.getAttribute('aria-valuenow'),
                max: +el.getAttribute('aria-valuemax')};
      }
      return null;
    }};
})()"""

_GEAR = "e => (e.dataset.qa || '').includes('settings-modal-control.button')"
_SUBTITLES = "e => (e.dataset.qa || '').includes('subtitlesNavItem')"
_TRACK = "e => e.getAttribute('role') === 'radio' && e.dataset.language === '%s'"
_TIMELINE = "e => e.getAttribute('aria-label') === 'Timeline'"


def _mouse(browser, kind: str, x: float, y: float, **more) -> None:
    browser.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, **more)


def _find(browser, test: str, what: str, wake: bool = True, seconds: float = 12) -> dict:
    until = time.time() + seconds
    n = 0
    while time.time() < until:
        n += 1
        if wake:
            _mouse(browser, "mouseMoved", 700 + n % 2 * 40, 500)
        time.sleep(0.25)
        found = browser.js(f"window.__dp.at({test})")
        if found:
            return found
    raise RecordError(f"Disney+'s player shows no {what}")


def _press(browser, x: float, y: float) -> None:
    _mouse(browser, "mouseMoved", x, y)
    time.sleep(0.15)
    for kind in ("mousePressed", "mouseReleased"):
        _mouse(browser, kind, x, y, button="left", clickCount=1)
    time.sleep(0.6)


def choose_subtitles(browser, language: str = "en") -> bool:
    """Turn a language's subtitles on; False when the title has none."""
    browser.js(_TOOLS)
    gear = _find(browser, _GEAR, "settings button")
    _press(browser, gear["x"], gear["y"])
    item = _find(browser, _SUBTITLES, "subtitles menu", wake=False)
    _press(browser, item["x"], item["y"])
    try:
        track = _find(browser, _TRACK % language, "such subtitles", wake=False, seconds=3)
    except RecordError:
        return False
    if track["checked"] != "true":
        _press(browser, track["x"], track["y"])
    return True


def to_start(browser) -> float:
    """Go to the beginning; the length of the title in seconds comes back."""
    browser.js(_TOOLS)
    line = _find(browser, _TIMELINE, "timeline")
    _press(browser, line["left"], line["y"])
    until = time.time() + 15
    while time.time() < until:
        line = _find(browser, _TIMELINE, "timeline")
        if line["now"] <= 3:
            if not line["max"] > 0:
                break
            return line["max"]
    raise RecordError("Disney+'s player would not go back to the start")
