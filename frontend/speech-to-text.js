/* =====================================================================
   speech-to-text.js  –  ONLY the speech recognition (mic -> text) part.
   No UI, no calls, no WebSocket code in here.

   Usage:
     if (STT.supported) {
       STT.start({
         lang: "hi-IN",
         onText:  (text, isFinal) => { ... },     // interim + final results
         onError: (message)       => { ... },     // human-readable mic errors
         shouldIgnore: () => false,               // return true to drop results (e.g. while TTS is playing)
         canRestart:   () => true                 // return false to stop auto-restarting
       });
       STT.pause();    // mute
       STT.resume();   // unmute
       STT.stop();     // end completely
     }
   ===================================================================== */
const STT = (() => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;

  let rec = null;      // current SpeechRecognition instance
  let wantOn = false;  // do we want the mic listening right now?
  let opts = {};

  function start(options) {
    if (!SR) return false;
    stop();
    opts = options || {};
    wantOn = true;

    const r = new SR();
    r.lang = opts.lang || "en-IN";
    r.continuous = true;
    r.interimResults = true;
    rec = r;

    r.onresult = e => {
      if (!wantOn) return;
      if (opts.shouldIgnore && opts.shouldIgnore()) return;
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        const text = res[0].transcript.trim();
        if (!text) continue;
        if (opts.onText) opts.onText(text, res.isFinal);
      }
    };

    // Browsers stop recognition after silence – restart it automatically.
    r.onend = () => {
      if (rec !== r || !wantOn) return;
      if (opts.canRestart && !opts.canRestart()) return;
      setTimeout(() => {
        if (rec === r && wantOn) { try { r.start(); } catch (_) {} }
      }, 400);
    };

    r.onerror = e => {
      if (e.error === "no-speech" || e.error === "aborted") return;
      const msg = e.error === "not-allowed"
        ? "Microphone blocked – allow mic access in the address bar"
        : "Mic problem: " + e.error;
      if (opts.onError) opts.onError(msg, e.error);
    };

    try { r.start(); } catch (_) {}
    return true;
  }

  function pause() {
    wantOn = false;
    try { rec && rec.stop(); } catch (_) {}
  }

  function resume() {
    if (!rec) return;
    wantOn = true;
    try { rec.start(); } catch (_) {}
  }

  function stop() {
    wantOn = false;
    const r = rec;
    rec = null;
    try { r && r.stop(); } catch (_) {}
  }

  return { supported: !!SR, start, pause, resume, stop };
})();
