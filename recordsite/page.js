// Runs in the player's page. The video is put in the browser's top layer, so
// the player's controls and captions stay out of the picture; a magenta sheet
// covers it whenever it is not playing, which marks those stretches for
// cutting out of the capture afterwards.
(captionSelectors) => {
  if (window.__rec) return;
  const deep = (root, selector, found = []) => {
    found.push(...root.querySelectorAll(selector));
    for (const el of root.querySelectorAll('*'))
      if (el.shadowRoot) deep(el.shadowRoot, selector, found);
    return found;
  };
  const rec = window.__rec = {
    video: null, cues: [], stalls: 0, running: false, done: '', t0: 0,
    frames: 0, firstFrame: null, lastFrame: null, rate: 1, encryptedBlack: false,
  };
  rec.find = () => {
    const videos = deep(document, 'video').filter(v => v.videoWidth && v.duration > 0);
    videos.sort((a, b) => b.duration - a.duration);
    return videos[0] || null;
  };
  rec.facts = () => {
    const v = rec.video || rec.find();
    return v && {
      width: v.videoWidth, height: v.videoHeight, duration: v.duration,
      time: v.currentTime, paused: v.paused, rate: v.playbackRate,
      tracks: [...v.textTracks].map(t => [t.kind, t.language, t.label, t.mode]),
      captionElements: captionSelectors.filter(s => deep(document, s).length),
      title: document.title, frames: rec.frames, first: rec.firstFrame,
      last: rec.lastFrame, stalls: rec.stalls, cues: rec.cues.length,
      done: rec.done, dropped: v.getVideoPlaybackQuality().droppedVideoFrames,
    };
  };
  // The usual gap between neighbouring frames; skipped ones do not sway it.
  const gaps = [];
  rec.fps = () => gaps.length ? 1 / gaps.sort((a, b) => a - b)[gaps.length >> 1] : 0;
  // For each stretch of unbroken playing: the media time it began at, and the
  // wall-clock moment that time was on screen, by the middle of many frames
  // (the first few after a start are shown late).
  const stretches = [];
  rec.stretches = () => stretches.map(({from, zeros}) => ({
    from, wall: (zeros.sort((a, b) => a - b)[zeros.length >> 1] + from / rec.rate * 1000) / 1000}));
  let broken = true;
  const sheet = document.createElement('div');
  const cover = on => {
    if (on && !sheet.matches(':popover-open')) sheet.showPopover();
    if (!on && sheet.matches(':popover-open')) sheet.hidePopover();
  };
  const FILL = 'position:fixed;inset:0;width:100vw;height:100vh;max-width:none;' +
    'max-height:none;margin:0;padding:0;border:0;transform:none;opacity:1;' +
    'visibility:visible;cursor:none;';
  rec.prepare = async atStart => {
    const v = rec.video = rec.find();
    if (!v) throw new Error('no video on the page');
    v.pause();
    sheet.popover = 'manual';
    sheet.style.cssText = FILL + 'background:#f0f;';
    document.documentElement.append(sheet);
    v.popover = 'manual';
    for (const rule of (FILL + 'object-fit:contain;background:#000;display:block').split(';')) {
      const [name, value] = rule.split(':');
      if (value) v.style.setProperty(name, value, 'important');
    }
    v.showPopover();
    cover(true);
    // A player already sent to its start has it as the first of its buffer.
    const start = atStart ? v.buffered.start(0) : 0;
    if (v.currentTime > start + 0.02) {
      const sought = new Promise(ok => v.addEventListener('seeked', ok, {once: true}));
      v.currentTime = start;
      await Promise.race([sought, new Promise(ok => setTimeout(ok, 15000))]);
    }
    if (Math.abs(v.currentTime - start) > 1)
      throw new Error('the player would not go back to the start');
    return rec.facts();
  };
  const shown = () => {
    const lines = [];
    for (const track of rec.video.textTracks) {
      if (track.mode === 'showing') track.mode = 'hidden';
      if (track.mode === 'hidden' && track.kind !== 'metadata')
        for (const cue of track.activeCues || []) lines.push(cue.text);
    }
    if (!lines.length)
      for (const selector of captionSelectors) {
        for (const el of deep(document, selector)) {
          const text = el.innerText.trim();
          if (text) lines.push(text);
        }
        if (lines.length) break;
      }
    return [...new Set(lines)].join('\n');
  };
  const finish = why => {
    if (rec.done) return;
    rec.done = why;
    rec.running = false;
    cover(true);
    rec.video.pause();
    if (rec.cues.length && rec.cues.at(-1).end === null)
      rec.cues.at(-1).end = rec.lastFrame - rec.t0;
  };
  rec.start = async (rate, until) => {
    const v = rec.video, source = v.currentSrc, length = v.duration;
    rec.rate = rate;
    v.preservesPitch = false;
    v.playbackRate = rate;
    v.addEventListener('waiting', () => {
      if (rec.running) { rec.stalls++; broken = true; cover(true); }
    });
    v.addEventListener('ended', () => finish('ended'));
    let last = '';
    const frame = (now, meta) => {
      if (rec.done) return;
      if (!rec.running) { rec.running = true; rec.t0 = rec.firstFrame = meta.mediaTime; }
      cover(false);
      if (v.currentSrc !== source || Math.abs(v.duration - length) > 5)
        return finish('the player moved on to something else');
      rec.frames++;
      if (broken) { stretches.push({from: meta.mediaTime, zeros: []}); broken = false; }
      const {zeros} = stretches.at(-1);
      if (zeros.length < 600)
        zeros.push(Date.now() - performance.now() + meta.expectedDisplayTime
                   - meta.mediaTime / rate * 1000);
      if (gaps.length < 2000 && meta.mediaTime > rec.lastFrame && rec.frames > 1)
        gaps.push(meta.mediaTime - rec.lastFrame);
      rec.lastFrame = meta.mediaTime;
      if (v.playbackRate !== rate) v.playbackRate = rate;
      const text = shown(), at = meta.mediaTime - rec.t0;
      if (text !== last) {
        if (rec.cues.length && rec.cues.at(-1).end === null) rec.cues.at(-1).end = at;
        if (text) rec.cues.push({start: at, end: null, text});
        last = text;
      }
      if (until && at >= until) return finish('asked length reached');
      v.requestVideoFrameCallback(frame);
    };
    v.requestVideoFrameCallback(frame);
    await v.play();
  };
}
