/* Audio-only recording: shared video is used only by the browser picker. */
window.SpeechCapture = {
  async open(mode, onEnded, onLevel) {
    const streams = [];
    const sinks = [];
    let context;
    let meter;
    let closed = false;
    const onContextState = () => {
      if (!closed && context && (context.state === "suspended" || context.state === "interrupted")) {
        context.resume().catch(() => {});
      }
    };
    const close = () => {
      if (closed) return;
      closed = true;
      clearInterval(meter);
      sinks.forEach((audioEl) => {
        try { audioEl.pause(); } catch (_) {}
        audioEl.srcObject = null;
      });
      sinks.length = 0;
      streams.forEach((s) => s.getTracks().forEach((t) => t.stop()));
      if (context) {
        context.removeEventListener("statechange", onContextState);
        context.close().catch(() => {});
      }
    };
    try {
      // Create and unlock AudioContext synchronously while the click gesture is active,
      // before awaiting getDisplayMedia (which can focus the Google Meet tab and background this tab).
      context = new AudioContext();
      context.addEventListener("statechange", onContextState);
      context.resume().catch(() => {});

      let shared;
      if (mode === "meeting") {
        if (!navigator.mediaDevices.getDisplayMedia) {
          throw new Error("Meeting audio sharing is unavailable. Open Speech Tool in Chrome.");
        }
        const controller = typeof window.CaptureController === "function"
          ? new window.CaptureController()
          : null;
        const displayOpts = {
          video: true,
          audio: {
            suppressLocalAudioPlayback: false,
            echoCancellation: false,
            noiseSuppression: false,
            autoGainControl: false,
          },
          systemAudio: "include",
          selfBrowserSurface: "exclude",
          surfaceSwitching: "include",
        };
        if (controller) displayOpts.controller = controller;
        // Invoke before any await: screen sharing requires a user gesture.
        try {
          shared = await navigator.mediaDevices.getDisplayMedia(displayOpts);
        } catch (err) {
          if (err && (err.name === "OverconstrainedError" || err.name === "TypeError")) {
            shared = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
          } else {
            throw err;
          }
        }
        if (controller && typeof controller.setFocusBehavior === "function") {
          try { controller.setFocusBehavior("no-focus-change"); } catch (_) {}
        }
        streams.push(shared);
        if (!shared.getAudioTracks().length) {
          throw new Error(
            "No meeting audio was shared. Choose the Google Meet tab and enable “Share tab audio”. Some apps/screens cannot share audio on this browser; use the meeting’s browser version. Nothing was recorded."
          );
        }
      }

      // In microphone-only mode, disable Chrome's echoCancellation and noiseSuppression so
      // Chrome does not cancel out Google Meet / Zoom / laptop speaker audio from the mic.
      // In meeting mode, keep echoCancellation on the mic so it does not double-record the tab.
      const micConstraints = mode === "meeting"
        ? { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }
        : { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true } };
      let mic = null;
      try {
        mic = await navigator.mediaDevices.getUserMedia(micConstraints);
      } catch (err) {
        if (err && (err.name === "OverconstrainedError" || err.name === "TypeError")) {
          mic = await navigator.mediaDevices.getUserMedia({ audio: true });
        } else if (shared) {
          // Meeting tab audio is already captured; keep recording it even if mic is unavailable.
          mic = null;
        } else {
          throw err;
        }
      }
      if (mic) streams.push(mic);

      if (shared && !shared.getAudioTracks().some((t) => t.readyState === "live")) {
        throw new Error("Meeting sharing ended before recording started. Choose the meeting audio again.");
      }

      if (context.state !== "running") {
        await context.resume();
      }
      if (context.state !== "running") {
        throw new Error("Audio did not start. Click the page, then Record again. Nothing was saved.");
      }

      const output = context.createMediaStreamDestination();
      const mixBus = typeof context.createDynamicsCompressor === "function"
        ? context.createDynamicsCompressor()
        : context.createGain();
      if (mixBus.threshold) {
        mixBus.threshold.value = -18;
        mixBus.knee.value = 18;
        mixBus.ratio.value = 3;
        mixBus.attack.value = 0.005;
        mixBus.release.value = 0.15;
      }
      mixBus.connect(output);

      const inputs = {};
      if (mic) inputs.microphone = mic;
      if (shared) {
        const meetingStream = new MediaStream(shared.getAudioTracks());
        inputs.meeting = meetingStream;
        // Work around Chromium bug where remote/tab MediaStream tracks routed only into
        // Web Audio createMediaStreamSource can stall or output silence without a muted sink.
        if (typeof Audio === "function") {
          const sink = new Audio();
          sink.muted = true;
          sink.srcObject = meetingStream;
          sink.play().catch(() => {});
          sinks.push(sink);
        }
      }

      const analysers = Object.entries(inputs).map(([name, stream]) => {
        const source = context.createMediaStreamSource(stream);
        const gain = context.createGain();
        gain.gain.value = (mic && shared) ? (name === "meeting" ? 1.0 : 0.85) : 1.0;
        source.connect(gain).connect(mixBus);
        const analyser = context.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        return [name, analyser, new Float32Array(analyser.fftSize)];
      });

      meter = setInterval(() => {
        const levels = {};
        analysers.forEach(([name, analyser, data]) => {
          analyser.getFloatTimeDomainData(data);
          levels[name] = Math.min(1, Math.sqrt(data.reduce((s, v) => s + v * v, 0) / data.length) * 5);
        });
        onLevel?.(levels);
      }, 150);

      if (shared) {
        shared.getTracks().forEach((t) => t.addEventListener("ended", onEnded, { once: true }));
      }
      streams.push(output.stream);
      return { stream: output.stream, close, micAttached: Boolean(mic) };
    } catch (error) {
      close();
      throw error;
    }
  },
};
