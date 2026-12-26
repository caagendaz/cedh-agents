// Native browser speech for the game replay. No network/API keys or stored audio.
// The replay clock owns timing. Captured speech is queued in timestamp order,
// never overlapped, and canceled on seeking or pausing. At accelerated
// playback it can lag the board; use 1x for listening to dense dialogue.
(function (root) {
  "use strict";

  const synth = root.speechSynthesis;
  const Utterance = root.SpeechSynthesisUtterance;
  const available = !!(synth && typeof Utterance === "function");
  const seatPitch = [0.92, 1.07, 0.83, 1.15];

  let entries = [], seats = [], cursor = 0, lastTime = null;
  let enabled = false, mode = "talk", volume = 1, speed = 1;
  let playing = false, voices = [], caption = null, callback = null;
  let pending = [], active = null, generation = 0, listening = false;

  function num(value, fallback) {
    return Number.isFinite(Number(value)) ? Number(value) : fallback;
  }
  function accepts(entry) {
    return mode === "all" || entry.kind === "talk";
  }
  function lowerBound(t) {
    let lo = 0, hi = entries.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (entries[mid].t < t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }
  function showCaption(entry) {
    if (caption === entry) return;
    caption = entry;
    if (typeof callback === "function") callback(entry);
  }
  function captionAt(t) {
    let index = lowerBound(t + 0.000001) - 1;
    while (index >= 0 && !accepts(entries[index])) index--;
    return index >= 0 ? entries[index] : null;
  }
  function refreshVoices() {
    if (!available) return;
    try {
      // Prefer English voices that work locally; browser voice availability
      // varies. Distinct voice indexes plus pitch distinguish the four seats.
      // Fall back to the browser's default if enumeration isn't supported.
      voices = (synth.getVoices() || []).slice();
      const english = voices.filter(v => /^en(?:[-_]|$)/i.test(v.lang || ""));
      voices = english.length ? english : [];
      const local = voices.filter(v => v.localService);
      if (local.length >= seats.length) voices = local;
      voices.sort((a, b) => (a.name || "").localeCompare(b.name || ""));
    } catch (_) { voices = []; }
  }
  function selectVoice(seat) {
    if (!voices.length) return null;
    const index = seats.findIndex(s => Number(s.seat) === Number(seat));
    const position = index >= 0 ? index : Math.max(0, num(seat, 0));
    return voices[position % voices.length];
  }
  function splitText(text) {
    // Long utterances can stall on some Chromium installations. Split only
    // at whitespace where feasible; no added words or editorial paraphrase.
    let remainder = text.trim(), parts = [];
    while (remainder.length > 210) {
      const slice = remainder.slice(0, 211);
      let cut = -1;
      for (let i = slice.length - 1; i >= 100; i--) {
        if (/[.!?;:]/.test(slice[i]) && /\s/.test(slice[i + 1] || "")) {
          cut = i + 1;
          break;
        }
      }
      if (cut < 0) {
        cut = slice.lastIndexOf(" ");
        if (cut < 1) cut = 210;
      }
      parts.push(remainder.slice(0, cut).trim());
      remainder = remainder.slice(cut).trim();
    }
    if (remainder) parts.push(remainder);
    return parts.filter(Boolean);
  }
  function cancel() {
    generation++;
    pending = [];
    const hadActive = !!active;
    active = null;
    if (available && hadActive) {
      // Invalidate callbacks before cancellation: some browsers fire onend
      // or onerror immediately inside cancel().
      try { synth.cancel(); } catch (_) {}
    }
  }
  function pump() {
    if (!available || !enabled || !playing || active) return;
    while (pending.length) {
      const entry = pending.shift();
      const chunks = splitText(entry.text);
      if (!chunks.length) continue;
      active = { entry, chunks, next: 0, token: generation };
      speakChunk();
      return;
    }
  }
  function speakChunk() {
    if (!active || !enabled || !playing) return;
    const state = active;
    if (state.next >= state.chunks.length) {
      active = null;
      pump();
      return;
    }
    showCaption(state.entry);
    const utterance = new Utterance(state.chunks[state.next++]);
    let voice = selectVoice(state.entry.seat);
    if (state.entry.kind === "decision" && (!voice || !voice.localService)) {
      // Private decision notes must never be sent to a remote voice service.
      const local = voices.filter(v => v.localService);
      if (!local.length) {
        active = null;
        pump();
        return;
      }
      voice = local[Math.abs(Number(state.entry.seat) || 0) % local.length];
    }
    if (voice) utterance.voice = voice;
    utterance.lang = voice ? voice.lang : "en-US";
    const index = seats.findIndex(s => Number(s.seat) === Number(state.entry.seat));
    const seat = index >= 0 ? index : num(state.entry.seat, 0);
    utterance.pitch = seatPitch[((seat % 4) + 4) % 4];
    utterance.rate = Math.min(2.25, Math.max(0.75, Math.sqrt(speed)));
    utterance.volume = volume;
    // Keep the utterance strongly referenced until completion.
    state.utterance = utterance;
    const finished = () => {
      if (state !== active || state.token !== generation || state.utterance !== utterance) return;
      state.utterance = null;
      speakChunk();
    };
    utterance.onend = finished;
    utterance.onerror = event => {
      if (state !== active || state.token !== generation || state.utterance !== utterance) return;
      if (event && /^(not-allowed|voice-unavailable|language-unavailable|synthesis-unavailable)$/.test(event.error || "")) {
        // Playback may have been blocked by the browser or voice unavailable.
        // Captions continue following the replay even if speech fails.
        pending = [];
        active = null;
        enabled = false;
        return;
      }
      finished();
    };
    try { synth.speak(utterance); }
    catch (_) {
      active = null;
      pending = [];
      enabled = false;
    }
  }

  function seek(t) {
    t = Math.max(0, num(t, 0));
    cancel();
    cursor = lowerBound(t - 0.000001);
    lastTime = t;
    showCaption(captionAt(t));
  }

  function init(speeches, roster, onCaption) {
    cancel();
    playing = false;
    seats = Array.isArray(roster) ? roster.slice().sort((a, b) => Number(a.seat) - Number(b.seat)) : [];
    entries = (Array.isArray(speeches) ? speeches : [])
      .filter(s => s && Number.isFinite(Number(s.t)) && typeof s.text === "string" && s.text.trim())
      .map(s => ({ t: Math.max(0, Number(s.t)), seat: Number(s.seat), text: s.text, kind: s.kind === "decision" ? "decision" : "talk" }))
      .sort((a, b) => a.t - b.t);
    callback = onCaption;
    caption = null;
    lastTime = null;
    cursor = 0;
    refreshVoices();
    if (available && !listening && typeof synth.addEventListener === "function") {
      synth.addEventListener("voiceschanged", refreshVoices);
      listening = true;
    }
    return available;
  }

  function sync(t, shouldPlay, playbackSpeed) {
    t = Math.max(0, num(t, 0));
    speed = Math.max(0.01, num(playbackSpeed, 1));
    shouldPlay = !!shouldPlay;
    if (lastTime === null) {
      lastTime = t;
      cursor = lowerBound(t - 0.000001);
    } else if (t < lastTime - 0.001 || t - lastTime > Math.max(6, speed * 6)) {
      // Defensive discontinuity handling even if a scrubber didn't call seek.
      seek(t);
    }
    if (!shouldPlay) {
      if (playing) cancel();
      playing = false;
      if (t !== lastTime) cursor = lowerBound(t - 0.000001);
      showCaption(captionAt(t));
      lastTime = t;
      return;
    }
    playing = true;
    let latest = null;
    while (cursor < entries.length && entries[cursor].t <= t + 0.000001) {
      const entry = entries[cursor++];
      if (!accepts(entry)) continue;
      latest = entry;
      if (enabled && available) pending.push(entry);
    }
    lastTime = t;
    if (enabled && available) pump();
    if ((!enabled || !available) && latest) showCaption(latest);
  }

  const api = {
    init,
    sync,
    seek,
    stop() {
      playing = false;
      cancel();
      // Keep a timeline caption visible while paused.
      if (lastTime !== null) showCaption(captionAt(lastTime));
    },
    setEnabled(value) {
      enabled = !!value && available;
      if (!enabled) {
        cancel();
        if (lastTime !== null) showCaption(captionAt(lastTime));
      } else {
        refreshVoices();
      }
      return enabled;
    },
    setMode(value) {
      const next = value === "all" ? "all" : "talk";
      if (next === mode) return mode;
      mode = next;
      if (lastTime !== null) seek(lastTime);
      return mode;
    },
    setVolume(value) {
      volume = Math.min(1, Math.max(0, num(value, 1)));
      return volume;
    },
    get supported() { return available; },
    get enabled() { return enabled; },
    get mode() { return mode; },
    get caption() { return caption; },
    get pending() { return pending.length + (active ? 1 : 0); }
  };
  root.ReplayVoice = api;
})(window);

