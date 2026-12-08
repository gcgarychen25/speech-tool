/* Live Lecture Studio UI layer — decoupled from app.js reliability core. */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const root = document.documentElement;
  const composerShell = $("composerShell");
  const lectureWorkspace = $("lectureWorkspace");
  const themeToggle = $("themeToggle");
  const collapseSidebarBtn = $("collapseSidebar");
  const expandSidebarBtn = $("expandSidebar");
  const sidebarBackdrop = $("sidebarBackdrop");
  const sideHeading = $("sideHeading");
  const searchTriggerLabel = $("searchTriggerLabel");
  const newItemBtn = $("newItem");

  const openSpotlightBtn = $("openSpotlight");
  const spotlightModal = $("spotlightModal");
  const spotlightInput = $("spotlightInput");
  const spotlightResults = $("spotlightResults");
  const spotlightCount = $("spotlightCount");

  const courseFilters = $("courseFilters");
  const historyEl = $("history");
  const engineStatus = $("engineStatus");
  const engineStatusLabel = $("engineStatusLabel");

  const tabLiveFeed = $("tabLiveFeed");
  const tabFullText = $("tabFullText");
  const tabAskMobile = $("tabAskMobile");
  const liveFeedView = $("liveFeedView");
  const fullTextView = $("fullTextView");
  const liveFeedScroll = $("liveFeedScroll");
  const liveFeedList = $("liveFeedList");
  const jumpLatestBtn = $("jumpLatest");
  const liveListeningBar = $("liveListeningBar");
  const liveChunkLabel = $("liveChunkLabel");
  const catchUpBtn = $("catchUpBtn");
  const catchUpLabel = $("catchUpLabel");
  const transcriptDetails = $("transcriptDetails");
  const polishedDetails = $("polishedDetails");
  const lecturePolished = $("lecturePolished");

  const anchorChip = $("anchorChip");
  const anchorChipText = $("anchorChipText");
  const clearAnchorBtn = $("clearAnchorBtn");
  const questionOut = $("questionOut");
  const questionRefine = $("questionRefine");
  const sendRefineBtn = $("sendRefineBtn");
  const questionContext = $("questionContext");
  const questionContextPill = $("questionContextPill");
  const questionSuggestion = $("questionSuggestion");
  const suggestedQuestion = $("suggestedQuestion");
  const questionEmptyHint = $("questionEmptyHint");
  const questionHistoryWrap = $("questionHistoryWrap");
  const questionHistorySummary = $("questionHistorySummary");
  const questionHistoryList = $("questionHistoryList");

  const recordBtn = $("record");
  const liveBadgeLabel = $("liveBadgeLabel");
  const audioSource = $("audioSource");
  const captureHint = $("captureHint");
  const privateScope = $("privateScope");
  const privateScopePill = $("privateScopePill");

  const SUN_SVG =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<circle cx="12" cy="12" r="4"/>' +
    '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>' +
    "</svg>";
  const MOON_SVG =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>' +
    "</svg>";

  const uiState = {
    session: null,
    historyItems: [],
    mode: "lecture",
    activeCourse: "",
    activeTab: "feed",
    anchorChunkId: null,
    lastChunkCount: 0,
    lastSessionId: null,
    recording: false,
    recordingMode: "lecture",
    chunkStartedAt: 0,
    chunkIndex: 0,
    rotating: false,
    questionHistory: new Map(), // sessionId -> string[]
    spotlightHits: [],
    spotlightIndex: 0,
    spotlightTimer: null,
    spotlightSeq: 0,
  };

  function fmtTime(sec) {
    const n = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(n / 60);
    const s = n % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function isMobileLayout() {
    return window.matchMedia && window.matchMedia("(max-width: 960px)").matches;
  }

  /* ==================== THEME TOGGLE ==================== */
  function syncThemeIcon() {
    if (!themeToggle) return;
    const isDark = root.dataset.theme === "dark";
    themeToggle.innerHTML = isDark ? SUN_SVG : MOON_SVG;
    themeToggle.title = isDark ? "Switch to light paper theme" : "Switch to dark studio theme";
    themeToggle.setAttribute("aria-label", themeToggle.title);
  }
  syncThemeIcon();

  if (themeToggle) {
    themeToggle.addEventListener("click", () => {
      const next = root.dataset.theme === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try { localStorage.setItem("speech-theme", next); } catch (_) {}
      syncThemeIcon();
    });
  }

  /* ==================== SIDEBAR COLLAPSE / DRAWER ==================== */
  function toggleSidebar(forceOpen) {
    if (isMobileLayout()) {
      const open = typeof forceOpen === "boolean"
        ? forceOpen
        : !document.body.classList.contains("mobile-sidebar-open");
      document.body.classList.toggle("mobile-sidebar-open", open);
      return;
    }
    const collapsed = typeof forceOpen === "boolean"
      ? !forceOpen
      : root.dataset.sidebarCollapsed !== "1";
    if (collapsed) {
      root.dataset.sidebarCollapsed = "1";
      try { localStorage.setItem("speech-sidebar-collapsed", "1"); } catch (_) {}
    } else {
      delete root.dataset.sidebarCollapsed;
      try { localStorage.removeItem("speech-sidebar-collapsed"); } catch (_) {}
    }
  }

  if (collapseSidebarBtn) collapseSidebarBtn.addEventListener("click", () => toggleSidebar(false));
  if (expandSidebarBtn) expandSidebarBtn.addEventListener("click", () => toggleSidebar(true));
  if (sidebarBackdrop) sidebarBackdrop.addEventListener("click", () => toggleSidebar(false));

  if (historyEl) {
    historyEl.addEventListener("click", (event) => {
      if (isMobileLayout() && event.target.closest(".hist") && !event.target.closest(".hist-del")) {
        document.body.classList.remove("mobile-sidebar-open");
      }
    });
  }

  /* ==================== ENGINE HEALTH PILL ==================== */
  async function pollEngineHealth() {
    if (!engineStatus || !engineStatusLabel) return;
    try {
      const res = await fetch("/api/health", { cache: "no-store" });
      if (!res.ok) throw new Error("health");
      const data = await res.json();
      const asr = data.asr || {};
      const state = asr.warmup_state || (asr.warm ? "ready" : "idle");
      const modelShort = (asr.model || "").includes("Qwen") ? "Qwen3-ASR" : "Local ASR";
      if (state === "ready" || asr.warm) {
        engineStatus.dataset.state = "ready";
        engineStatusLabel.textContent = `${modelShort} ready`;
        engineStatus.title = `${asr.backend || "ASR"} (${asr.model || "local"}) ready`;
      } else if (state === "warming") {
        engineStatus.dataset.state = "warming";
        engineStatusLabel.textContent = `Warming ${modelShort}…`;
        setTimeout(pollEngineHealth, 4000);
      } else if (state === "failed" || asr.warmup_error) {
        engineStatus.dataset.state = "error";
        engineStatusLabel.textContent = "ASR check needed";
        engineStatus.title = asr.warmup_error || "ASR warmup error";
      } else {
        engineStatus.dataset.state = "ready";
        engineStatusLabel.textContent = `${modelShort} ready`;
      }
    } catch (_) {
      engineStatus.dataset.state = "idle";
      engineStatusLabel.textContent = "Local ASR";
    }
  }
  pollEngineHealth();

  /* ==================== VIEW TABS (LIVE FEED / FULL TEXT / ASK) ==================== */
  function setActiveTab(tab) {
    uiState.activeTab = tab;
    if (lectureWorkspace) lectureWorkspace.dataset.pane = tab;
    const isFeed = tab === "feed";
    const isFull = tab === "full";
    const isAsk = tab === "question";

    if (tabLiveFeed) {
      tabLiveFeed.classList.toggle("active", isFeed);
      tabLiveFeed.setAttribute("aria-selected", String(isFeed));
    }
    if (tabFullText) {
      tabFullText.classList.toggle("active", isFull);
      tabFullText.setAttribute("aria-selected", String(isFull));
    }
    if (tabAskMobile) {
      tabAskMobile.classList.toggle("active", isAsk);
      tabAskMobile.setAttribute("aria-selected", String(isAsk));
    }

    if (liveFeedView) liveFeedView.hidden = !isFeed;
    if (fullTextView) fullTextView.hidden = !isFull;

    // Expand full text sections automatically when user switches to Full Text tab.
    if (isFull) {
      if (transcriptDetails) transcriptDetails.open = true;
      if (polishedDetails && lecturePolished && lecturePolished.value.trim()) {
        polishedDetails.open = true;
      }
    }
  }

  if (tabLiveFeed) tabLiveFeed.addEventListener("click", () => setActiveTab("feed"));
  if (tabFullText) tabFullText.addEventListener("click", () => setActiveTab("full"));
  if (tabAskMobile) tabAskMobile.addEventListener("click", () => setActiveTab("question"));

  /* ==================== LIVE FEED ("WHAT WAS JUST SAID") ==================== */
  function isNearFeedBottom() {
    if (!liveFeedScroll) return true;
    const gap = liveFeedScroll.scrollHeight - liveFeedScroll.scrollTop - liveFeedScroll.clientHeight;
    return gap <= 96;
  }

  function scrollFeedToBottom(smooth = true) {
    if (!liveFeedScroll) return;
    liveFeedScroll.scrollTo({
      top: liveFeedScroll.scrollHeight,
      behavior: smooth ? "smooth" : "auto",
    });
    if (jumpLatestBtn) jumpLatestBtn.hidden = true;
  }

  if (liveFeedScroll && jumpLatestBtn) {
    liveFeedScroll.addEventListener("scroll", () => {
      if (isNearFeedBottom()) jumpLatestBtn.hidden = true;
    });
    jumpLatestBtn.addEventListener("click", () => scrollFeedToBottom(true));
  }

  function renderEmptyFeed() {
    const empty = document.createElement("div");
    empty.className = "feed-empty";
    empty.id = "feedEmptyState";
    empty.innerHTML =
      '<div class="feed-empty-mark" aria-hidden="true">' +
      '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">' +
      '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>' +
      '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/>' +
      '<line x1="12" y1="19" x2="12" y2="22"/>' +
      "</svg>" +
      "</div>" +
      `<h2>${uiState.recording ? "Listening to lecture…" : "Ready when lecture begins"}</h2>` +
      `<p>${
        uiState.recording
          ? "The first segment will stream in once committed — or press Catch up now (⌘.) anytime to pull the latest seconds immediately."
          : "Press Record or ⌃⌥L. Spoken text streams here minute by minute — hit Catch up now (⌘.) anytime to pull the latest seconds immediately."
      }</p>`;
    return empty;
  }

  function renderLiveFeed(session, seed = false) {
    if (!liveFeedList) return;
    const wasNearBottom = isNearFeedBottom();
    const prevCount = uiState.lastChunkCount;
    const prevSessionId = uiState.lastSessionId;
    const chunks = Array.isArray(session?.chunks) ? session.chunks : [];

    liveFeedList.replaceChildren();

    if (!chunks.length) {
      liveFeedList.appendChild(renderEmptyFeed());
      uiState.lastChunkCount = 0;
      uiState.lastSessionId = session?.id || null;
      if (jumpLatestBtn) jumpLatestBtn.hidden = true;
      return;
    }

    // Identify the newest chunk with real speech text.
    let latestSpeechIndex = -1;
    for (let i = chunks.length - 1; i >= 0; i--) {
      const c = chunks[i];
      if (!c.skip_merge && (c.raw_transcript || "").trim()) {
        latestSpeechIndex = i;
        break;
      }
    }

    let offsetSeconds = 0;
    chunks.forEach((chunk, idx) => {
      const timeLabel = fmtTime(offsetSeconds);
      offsetSeconds += Number(chunk.duration_seconds || 0);
      const raw = (chunk.raw_transcript || "").trim();
      const pending = chunk.asr_status === "pending" || chunk.asr_status === "running";

      if (pending) {
        const card = document.createElement("div");
        card.className = "feed-block feed-block-pending";
        card.innerHTML =
          `<span class="feed-time">${timeLabel}</span>` +
          `<span class="wave-bars" aria-hidden="true"><span></span><span></span><span></span></span>` +
          `<span>Transcribing part ${(chunk.chunk_index ?? idx) + 1}…</span>`;
        liveFeedList.appendChild(card);
        return;
      }

      if (chunk.skip_merge || !raw) {
        const whisper = document.createElement("div");
        whisper.className = "feed-block-whisper";
        const reason = chunk.asr_status === "failed"
          ? "Transcription needs retry"
          : chunk.skip_merge
            ? "Background noise skipped"
            : "No speech detected";
        whisper.innerHTML = `<span class="feed-time">${timeLabel}</span><span>· ${reason}</span>`;
        liveFeedList.appendChild(whisper);
        return;
      }

      const isLatest = idx === latestSpeechIndex;
      const isAnchored = Boolean(uiState.anchorChunkId && uiState.anchorChunkId === chunk.id);

      const card = document.createElement("article");
      card.className = "feed-block";
      if (isLatest) card.classList.add("is-latest");
      if (isAnchored) card.classList.add("is-anchored");
      card.dataset.chunkId = chunk.id;

      const head = document.createElement("div");
      head.className = "feed-block-head";

      const meta = document.createElement("div");
      meta.className = "feed-block-meta";

      const timeEl = document.createElement("span");
      timeEl.className = "feed-time";
      timeEl.textContent = timeLabel;
      meta.appendChild(timeEl);

      if (isAnchored) {
        const badge = document.createElement("span");
        badge.className = "feed-badge feed-badge-anchored";
        badge.textContent = "Anchored";
        meta.appendChild(badge);
      } else if (isLatest) {
        const badge = document.createElement("span");
        badge.className = "feed-badge";
        badge.textContent = "Latest";
        meta.appendChild(badge);
      }

      const askBtn = document.createElement("button");
      askBtn.type = "button";
      askBtn.className = "feed-ask-btn";
      askBtn.textContent = isAnchored ? "✓ Anchored" : "? Ask about this";
      askBtn.title = isAnchored
        ? "Click to clear anchor"
        : "Anchor this part to Craft a Question";
      askBtn.addEventListener("click", () => {
        if (!window.SpeechStudio) return;
        if (uiState.anchorChunkId === chunk.id) {
          window.SpeechStudio.clearAnchorChunk();
          return;
        }
        const snippet = raw.length > 56 ? `${raw.slice(0, 56).trim()}…` : raw;
        window.SpeechStudio.setAnchorChunk(chunk.id, `${timeLabel} · "${snippet}"`);
        if (questionContext && !questionContext.checked) {
          questionContext.checked = true;
          syncQuestionContextPill();
        }
        if (window.matchMedia && window.matchMedia("(max-width: 820px)").matches) {
          setActiveTab("question");
        }
        window.dispatchEvent(new CustomEvent("speech:question-panel", { detail: { panel: "craft" } }));
        if (questionOut) questionOut.focus();
      });

      head.appendChild(meta);
      head.appendChild(askBtn);

      const body = document.createElement("p");
      body.className = "feed-text";
      body.textContent = raw;

      card.appendChild(head);
      card.appendChild(body);
      liveFeedList.appendChild(card);
    });

    const silentOrNoise = (session?.empty_transcript_chunks || 0) >= 1 || (session?.noise_transcript_chunks || 0) >= 2;
    const noSpeechYet = latestSpeechIndex === -1 && silentOrNoise;
    if (noSpeechYet && audioSource && audioSource.value === "microphone") {
      const tip = document.createElement("div");
      tip.className = "meeting-source-tip";
      tip.id = "meetingSourceTip";
      const heading = document.createElement("strong");
      heading.textContent = "Not hearing speech? Recording Google Meet or Zoom?";
      const body = document.createElement("span");
      body.textContent = uiState.recording
        ? "Mic-only mode cannot hear remote speakers through headphones. Stop recording, switch to “Google Meet / Tab + Mic” in the bottom-left bar, and share the meeting tab with “Share tab audio” enabled."
        : "Mic-only mode cannot hear remote speakers through headphones. Switch to “Google Meet / Tab + Mic”, click Record, and choose the Google Meet tab with “Share tab audio” enabled.";
      tip.appendChild(heading);
      tip.appendChild(body);
      if (!uiState.recording) {
        const actions = document.createElement("div");
        actions.className = "meeting-source-tip-actions";
        const switchBtn = document.createElement("button");
        switchBtn.type = "button";
        switchBtn.textContent = "Switch to Google Meet / Tab + Mic";
        switchBtn.addEventListener("click", () => {
          audioSource.value = "meeting";
          audioSource.dispatchEvent(new Event("change"));
          if (recordBtn) recordBtn.focus();
        });
        actions.appendChild(switchBtn);
        tip.appendChild(actions);
      }
      liveFeedList.prepend(tip);
    }

    const sameSession = session?.id && session.id === prevSessionId;
    const grew = sameSession && chunks.length > prevCount;
    uiState.lastChunkCount = chunks.length;
    uiState.lastSessionId = session?.id || null;

    if (seed || !sameSession) {
      requestAnimationFrame(() => scrollFeedToBottom(false));
    } else if (grew) {
      if (wasNearBottom) {
        requestAnimationFrame(() => scrollFeedToBottom(true));
      } else if (jumpLatestBtn) {
        jumpLatestBtn.hidden = false;
      }
    }
  }

  /* ==================== LIVE LISTENING BAR & CATCH UP NOW ==================== */
  let liveBarTimer = null;

  function updateLiveListeningBar() {
    const active = uiState.recording && uiState.recordingMode === "lecture";
    if (liveListeningBar) liveListeningBar.hidden = !active;
    if (!active) {
      if (liveBarTimer) {
        clearInterval(liveBarTimer);
        liveBarTimer = null;
      }
      return;
    }
    const studio = window.SpeechStudio ? window.SpeechStudio.getState() : uiState;
    const elapsed = studio.chunkStartedAt
      ? Math.max(0, Math.floor((Date.now() - studio.chunkStartedAt) / 1000))
      : 0;
    const partNum = (studio.chunkIndex || 0) + 1;
    if (liveChunkLabel) {
      liveChunkLabel.textContent = studio.rotating
        ? `Pulling latest seconds (Part ${partNum})…`
        : `Listening · Part ${partNum} · ${fmtTime(elapsed)}`;
    }
    if (catchUpBtn && catchUpLabel) {
      const canFlush = !studio.rotating && studio.captureReadyState !== "pending" && elapsed >= 3;
      catchUpBtn.disabled = !canFlush;
      catchUpLabel.textContent = studio.rotating ? "Pulling latest…" : "Catch up now";
    }
  }

  function ensureLiveBarTicker() {
    updateLiveListeningBar();
    if (uiState.recording && uiState.recordingMode === "lecture") {
      if (!liveBarTimer) liveBarTimer = setInterval(updateLiveListeningBar, 400);
    } else if (liveBarTimer) {
      clearInterval(liveBarTimer);
      liveBarTimer = null;
    }
  }

  function triggerCatchUp() {
    if (!window.SpeechStudio) return;
    const res = window.SpeechStudio.catchUpNow();
    if (res.ok) {
      updateLiveListeningBar();
      scrollFeedToBottom(true);
    }
  }

  if (catchUpBtn) catchUpBtn.addEventListener("click", triggerCatchUp);

  /* ==================== QUESTION STUDIO ENHANCEMENTS ==================== */
  function syncQuestionContextPill() {
    if (!questionContext || !questionContextPill) return;
    questionContextPill.classList.toggle("is-on", questionContext.checked);
  }
  if (questionContext) {
    questionContext.addEventListener("change", syncQuestionContextPill);
    syncQuestionContextPill();
  }

  function syncQuestionEmptyHint() {
    if (!questionEmptyHint || !questionSuggestion) return;
    questionEmptyHint.hidden = !questionSuggestion.hidden;
  }
  syncQuestionEmptyHint();

  if (questionSuggestion) {
    new MutationObserver(syncQuestionEmptyHint).observe(questionSuggestion, {
      attributes: true,
      attributeFilter: ["hidden"],
    });
  }

  if (clearAnchorBtn) {
    clearAnchorBtn.addEventListener("click", () => {
      if (window.SpeechStudio) window.SpeechStudio.clearAnchorChunk();
    });
  }

  if (sendRefineBtn && questionRefine) {
    sendRefineBtn.addEventListener("click", () => {
      if (window.SpeechStudio) window.SpeechStudio.draftQuestion();
    });
  }

  function renderQuestionHistory(sessionId) {
    if (!questionHistoryWrap || !questionHistoryList || !questionHistorySummary) return;
    const list = sessionId ? (uiState.questionHistory.get(sessionId) || []) : [];
    const currentText = (suggestedQuestion?.textContent || "").trim();
    const earlier = list.filter((q) => q !== currentText);
    if (!earlier.length) {
      questionHistoryWrap.hidden = true;
      questionHistoryList.replaceChildren();
      return;
    }
    questionHistoryWrap.hidden = false;
    questionHistorySummary.textContent = `Earlier drafts (${earlier.length})`;
    questionHistoryList.replaceChildren();
    earlier.slice().reverse().forEach((q) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "q-prev-item";
      btn.textContent = q;
      btn.title = "Click to view this draft above";
      btn.addEventListener("click", () => {
        if (suggestedQuestion && questionSuggestion) {
          suggestedQuestion.textContent = q;
          questionSuggestion.hidden = false;
          syncQuestionEmptyHint();
          renderQuestionHistory(sessionId);
        }
      });
      questionHistoryList.appendChild(btn);
    });
  }

  /* ==================== SIDEBAR ARCHIVE: COURSE CHIPS + DATE GROUPS ==================== */
  function dateGroupLabel(isoStr) {
    if (!isoStr) return "Earlier";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return "Earlier";
    const now = new Date();
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const startOfItem = new Date(dt.getFullYear(), dt.getMonth(), dt.getDate());
    const diffDays = Math.round((startOfToday - startOfItem) / 86400000);
    if (diffDays <= 0) return "Today";
    if (diffDays === 1) return "Yesterday";
    if (diffDays <= 7) return "This Week";
    return "Earlier";
  }

  function decorateHistory() {
    if (!historyEl) return;
    // Strip previously inserted group labels so decoration is idempotent.
    historyEl.querySelectorAll(".hist-group-label").forEach((node) => node.remove());

    const buttons = Array.from(historyEl.querySelectorAll(".hist"));
    const isLectureMode = uiState.mode !== "note";

    // Filter by active course chip in lecture mode.
    let visibleButtons = [];
    for (const btn of buttons) {
      const course = (btn.dataset.course || "").trim();
      const match = !isLectureMode || !uiState.activeCourse || course === uiState.activeCourse;
      btn.hidden = !match;
      if (match) visibleButtons.push(btn);
    }

    // Insert Today / Yesterday / This Week / Earlier headers.
    let currentGroup = "";
    for (const btn of visibleButtons) {
      const group = dateGroupLabel(btn.dataset.ts);
      if (group !== currentGroup) {
        currentGroup = group;
        const label = document.createElement("div");
        label.className = "hist-group-label";
        label.textContent = group;
        historyEl.insertBefore(label, btn);
      }
    }
  }

  function renderCourseFilters(items) {
    if (!courseFilters) return;
    if (uiState.mode === "note") {
      courseFilters.hidden = true;
      courseFilters.replaceChildren();
      return;
    }
    const counts = new Map();
    for (const item of items || []) {
      const c = (item.course || "").trim();
      if (!c) continue;
      counts.set(c, (counts.get(c) || 0) + 1);
    }
    const courses = Array.from(counts.keys());
    if (courses.length < 2) {
      uiState.activeCourse = "";
      courseFilters.hidden = true;
      courseFilters.replaceChildren();
      return;
    }
    if (uiState.activeCourse && !counts.has(uiState.activeCourse)) {
      uiState.activeCourse = "";
    }
    courseFilters.hidden = false;
    courseFilters.replaceChildren();

    const makeChip = (label, value) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "course-chip";
      if (uiState.activeCourse === value) chip.classList.add("active");
      chip.textContent = label;
      chip.addEventListener("click", () => {
        uiState.activeCourse = value;
        renderCourseFilters(uiState.historyItems);
        decorateHistory();
      });
      return chip;
    };

    courseFilters.appendChild(makeChip("All", ""));
    courses.slice(0, 12).forEach((course) => {
      courseFilters.appendChild(makeChip(course, course));
    });
  }

  /* ==================== CENTERED ⌘K SPOTLIGHT MODAL ==================== */
  function openSpotlight() {
    if (!spotlightModal || !spotlightInput) return;
    spotlightModal.hidden = false;
    spotlightInput.value = "";
    uiState.spotlightIndex = 0;
    renderSpotlightLocal("");
    requestAnimationFrame(() => spotlightInput.focus());
  }

  function closeSpotlight() {
    if (!spotlightModal) return;
    spotlightModal.hidden = true;
    clearTimeout(uiState.spotlightTimer);
  }

  function selectSpotlightHit(hit) {
    closeSpotlight();
    if (!hit || !hit.id || !window.SpeechStudio) return;
    const kind = hit.kind === "note" ? "note" : "session";
    window.SpeechStudio.selectItem(kind, hit.id);
    if (kind === "session") setActiveTab("feed");
  }

  function renderSpotlightList(hits, sectionLabel) {
    if (!spotlightResults) return;
    uiState.spotlightHits = hits;
    uiState.spotlightIndex = Math.min(uiState.spotlightIndex, Math.max(0, hits.length - 1));
    spotlightResults.replaceChildren();

    if (spotlightCount) {
      spotlightCount.textContent = hits.length
        ? `${hits.length} result${hits.length === 1 ? "" : "s"}`
        : "";
    }

    if (!hits.length) {
      const empty = document.createElement("div");
      empty.className = "spot-empty";
      empty.textContent = spotlightInput?.value.trim()
        ? "No matching lectures or transcripts found."
        : "No past lectures yet.";
      spotlightResults.appendChild(empty);
      return;
    }

    if (sectionLabel) {
      const sec = document.createElement("div");
      sec.className = "spot-section-label";
      sec.textContent = sectionLabel;
      spotlightResults.appendChild(sec);
    }

    hits.forEach((hit, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "spot-hit";
      if (idx === uiState.spotlightIndex) btn.classList.add("selected");

      const top = document.createElement("div");
      top.className = "spot-hit-top";

      const title = document.createElement("span");
      title.className = "spot-hit-title";
      title.textContent = hit.title || "Untitled lecture";
      top.appendChild(title);

      if (hit.tag) {
        const tag = document.createElement("span");
        tag.className = "spot-hit-tag";
        tag.textContent = hit.tag;
        top.appendChild(tag);
      }

      btn.appendChild(top);

      if (hit.snippet) {
        const snip = document.createElement("span");
        snip.className = "spot-hit-snippet";
        snip.textContent = hit.snippet;
        btn.appendChild(snip);
      }

      btn.addEventListener("mouseenter", () => {
        uiState.spotlightIndex = idx;
        updateSpotlightHighlight();
      });
      btn.addEventListener("click", () => selectSpotlightHit(hit));
      spotlightResults.appendChild(btn);
    });
  }

  function updateSpotlightHighlight() {
    if (!spotlightResults) return;
    const nodes = spotlightResults.querySelectorAll(".spot-hit");
    nodes.forEach((node, idx) => {
      node.classList.toggle("selected", idx === uiState.spotlightIndex);
      if (idx === uiState.spotlightIndex) node.scrollIntoView({ block: "nearest" });
    });
  }

  function renderSpotlightLocal(query) {
    const q = (query || "").trim().toLowerCase();
    const items = uiState.historyItems || [];
    const matched = items
      .filter((item) => {
        if (!q) return true;
        const hay = `${item.course || ""} ${item.title || ""}`.toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 10)
      .map((item) => ({
        id: item.id,
        kind: item.kind,
        title: item.kind === "note"
          ? item.title
          : `${item.course ? `${item.course} · ` : ""}${item.title || "Lecture"}`,
        tag: item.course || (item.kind === "note" ? "Note" : "Lecture"),
        snippet: `${fmtTime(item.duration_seconds)} · ${
          item.kind === "note" ? `${item.turn_count} turns` : `${item.chunk_count} parts`
        }`,
      }));
    renderSpotlightList(matched, q ? "Matching titles" : "Recent lectures");
  }

  async function runSpotlightRemote(query) {
    const seq = ++uiState.spotlightSeq;
    try {
      const res = await fetch(`/api/context/search?q=${encodeURIComponent(query)}&limit=12`);
      if (!res.ok || seq !== uiState.spotlightSeq) return;
      const data = await res.json();
      const rawHits = Array.isArray(data.results) ? data.results : [];
      const hits = rawHits
        .filter((h) => h.source_kind === "session" || h.source_kind === "note")
        .map((h) => ({
          id: h.source_id,
          kind: h.source_kind === "note" ? "note" : "session",
          title: h.title || h.source_id || "Lecture",
          tag: h.source_kind === "note" ? "Note" : "Lecture",
          snippet: (h.snippet || "").replace(/\s+/g, " ").trim(),
        }));
      if (hits.length) {
        renderSpotlightList(hits, "Transcript & lecture matches");
      } else {
        renderSpotlightLocal(query);
      }
    } catch (_) {
      // Keep local matches if FTS5 request fails.
    }
  }

  if (openSpotlightBtn) openSpotlightBtn.addEventListener("click", openSpotlight);
  if (spotlightModal) {
    spotlightModal.addEventListener("click", (event) => {
      if (event.target === spotlightModal) closeSpotlight();
    });
  }
  if (spotlightInput) {
    spotlightInput.addEventListener("input", () => {
      const q = spotlightInput.value.trim();
      uiState.spotlightIndex = 0;
      renderSpotlightLocal(q);
      clearTimeout(uiState.spotlightTimer);
      if (q.length >= 2) {
        uiState.spotlightTimer = setTimeout(() => runSpotlightRemote(q), 160);
      }
    });
    spotlightInput.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeSpotlight();
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        if (uiState.spotlightHits.length) {
          uiState.spotlightIndex = (uiState.spotlightIndex + 1) % uiState.spotlightHits.length;
          updateSpotlightHighlight();
        }
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        if (uiState.spotlightHits.length) {
          uiState.spotlightIndex =
            (uiState.spotlightIndex - 1 + uiState.spotlightHits.length) % uiState.spotlightHits.length;
          updateSpotlightHighlight();
        }
      } else if (event.key === "Enter") {
        event.preventDefault();
        const hit = uiState.spotlightHits[uiState.spotlightIndex];
        if (hit) selectSpotlightHit(hit);
      }
    });
  }

  /* ==================== DOCK & RECORDING STATE SYNC ==================== */
  function syncRecordingVisuals() {
    const live = Boolean(recordBtn && recordBtn.classList.contains("live"));
    if (composerShell) composerShell.classList.toggle("is-recording", live);
    if (liveBadgeLabel) {
      if (live) {
        liveBadgeLabel.textContent = "Recording";
      } else if (uiState.session && uiState.session.duration_seconds) {
        liveBadgeLabel.textContent = fmtTime(uiState.session.duration_seconds);
      } else {
        liveBadgeLabel.textContent = "Ready";
      }
    }
  }

  if (recordBtn) {
    new MutationObserver(syncRecordingVisuals).observe(recordBtn, {
      attributes: true,
      attributeFilter: ["class"],
    });
  }

  function syncPrivacyPill() {
    if (!privateScope || !privateScopePill) return;
    privateScopePill.classList.toggle("is-private", privateScope.checked);
  }
  if (privateScope) {
    privateScope.addEventListener("change", syncPrivacyPill);
    syncPrivacyPill();
  }

  function syncCaptureHintVisibility() {
    if (!audioSource || !captureHint) return;
    captureHint.classList.toggle("is-meeting", audioSource.value === "meeting");
  }
  if (audioSource) {
    audioSource.addEventListener("change", syncCaptureHintVisibility);
    syncCaptureHintVisibility();
  }

  /* ==================== APP.JS STUDIO EVENT SUBSCRIPTIONS ==================== */
  window.addEventListener("speech:mode", (event) => {
    const mode = event.detail?.mode || "lecture";
    uiState.mode = mode;
    const isNote = mode === "note";
    if (sideHeading) sideHeading.textContent = isNote ? "Notes" : "Lectures";
    if (searchTriggerLabel) searchTriggerLabel.textContent = isNote ? "Search notes…" : "Search lectures…";
    if (newItemBtn) newItemBtn.title = isNote ? "New note" : "New lecture";
    renderCourseFilters(uiState.historyItems);
    decorateHistory();
  });

  window.addEventListener("speech:history", (event) => {
    uiState.mode = event.detail?.mode || uiState.mode;
    uiState.historyItems = event.detail?.items || [];
    renderCourseFilters(uiState.historyItems);
    decorateHistory();
  });

  window.addEventListener("speech:session", (event) => {
    const session = event.detail?.session || null;
    const seed = Boolean(event.detail?.seed);
    uiState.session = session;
    if (privateScope && session) {
      privateScope.checked = session.privacy_scope === "private";
      syncPrivacyPill();
    }
    renderLiveFeed(session, seed);
    syncRecordingVisuals();
    renderQuestionHistory(session?.id || null);
  });

  window.addEventListener("speech:recording", (event) => {
    uiState.recording = Boolean(event.detail?.recording);
    uiState.recordingMode = event.detail?.mode || uiState.mode;
    uiState.chunkStartedAt = event.detail?.chunkStartedAt || Date.now();
    uiState.chunkIndex = event.detail?.chunkIndex || 0;
    uiState.rotating = Boolean(event.detail?.rotating);
    syncRecordingVisuals();
    ensureLiveBarTicker();
    if (!uiState.session?.chunks?.length) {
      renderLiveFeed(uiState.session, false);
    }
  });

  window.addEventListener("speech:anchor", (event) => {
    const chunkId = event.detail?.chunkId || null;
    const label = event.detail?.label || "";
    uiState.anchorChunkId = chunkId;
    if (anchorChip && anchorChipText) {
      anchorChip.hidden = !chunkId;
      anchorChipText.textContent = chunkId ? `Anchored · ${label}` : "";
    }
    renderLiveFeed(uiState.session, false);
  });

  window.addEventListener("speech:question-suggestion", (event) => {
    const sid = event.detail?.sessionId;
    const q = (event.detail?.result?.question || "").trim();
    syncQuestionEmptyHint();
    if (sid && q) {
      const list = uiState.questionHistory.get(sid) || [];
      if (!list.includes(q)) {
        list.push(q);
        uiState.questionHistory.set(sid, list);
      }
      renderQuestionHistory(sid);
    }
  });

  /* ==================== GLOBAL KEYBOARD SHORTCUTS ==================== */
  document.addEventListener("keydown", (event) => {
    const tag = event.target?.tagName || "";
    const inEditable = ["INPUT", "TEXTAREA", "SELECT"].includes(tag) || event.target?.isContentEditable;

    // ⌘K / Ctrl+K -> Spotlight Search
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (spotlightModal && !spotlightModal.hidden) closeSpotlight();
      else openSpotlight();
      return;
    }

    // ⌘. / Ctrl+. -> Catch up now (flush current lecture chunk without stopping)
    if ((event.metaKey || event.ctrlKey) && event.key === ".") {
      if (uiState.recording && uiState.recordingMode === "lecture") {
        event.preventDefault();
        triggerCatchUp();
      }
      return;
    }

    // Esc closes Spotlight or mobile sidebar
    if (event.key === "Escape") {
      if (spotlightModal && !spotlightModal.hidden) {
        event.preventDefault();
        closeSpotlight();
      } else if (document.body.classList.contains("mobile-sidebar-open")) {
        event.preventDefault();
        toggleSidebar(false);
      }
      return;
    }

    // '[' toggles sidebar when not typing
    if (!inEditable && !event.metaKey && !event.ctrlKey && !event.altKey && event.key === "[") {
      event.preventDefault();
      toggleSidebar();
    }
  });

  /* Initial boot sync if app.js already initialized before ui.js ran */
  if (window.SpeechStudio) {
    const s = window.SpeechStudio.getState();
    uiState.mode = s.mode || "lecture";
    uiState.recording = Boolean(s.recording);
    uiState.recordingMode = s.recordingMode || uiState.mode;
    uiState.session = s.session || null;
    if (sideHeading) sideHeading.textContent = uiState.mode === "note" ? "Notes" : "Lectures";
    syncRecordingVisuals();
    ensureLiveBarTicker();
  }

  /* ==================== ACTIVE DEPLOYMENT ACTION & ERROR TELEMETRY ==================== */
  const telemetryQueue = [];
  let telemetryTimer = null;
  let lastRecordingState = uiState.recording;
  let lastRecordingStartedAt = 0;
  let lastTipSessionId = null;

  function activeSessionId() {
    const s = window.SpeechStudio ? window.SpeechStudio.getState() : uiState;
    return (s && s.selectedKind === "session" && s.selectedId) ? s.selectedId : null;
  }

  function flushTelemetry(useBeacon = false) {
    if (telemetryTimer) {
      clearTimeout(telemetryTimer);
      telemetryTimer = null;
    }
    if (!telemetryQueue.length) return;
    const batch = telemetryQueue.splice(0, 50);
    const body = JSON.stringify({ events: batch });
    try {
      if (useBeacon && navigator.sendBeacon) {
        navigator.sendBeacon("/api/telemetry", new Blob([body], { type: "application/json" }));
        return;
      }
      fetch("/api/telemetry", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        keepalive: true,
      }).catch(() => {});
    } catch (_) {}
  }

  function track(name, meta = {}, kind = "action", level = "info") {
    telemetryQueue.push({
      name,
      kind,
      level,
      session_id: activeSessionId(),
      meta,
    });
    if (level === "error" || telemetryQueue.length >= 12) {
      flushTelemetry(false);
    } else if (!telemetryTimer) {
      telemetryTimer = setTimeout(() => flushTelemetry(false), 2500);
    }
  }

  window.SpeechTelemetry = { track, flush: flushTelemetry };

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flushTelemetry(true);
  });
  window.addEventListener("pagehide", () => flushTelemetry(true));

  // Capture browser-side runtime errors and unhandled promise rejections.
  window.addEventListener("error", (event) => {
    const src = (event.filename || "").split("/").pop() || "";
    track(
      "js_error",
      {
        error_code: event.error?.name || "Error",
        error_detail: String(event.message || event.error?.message || "Uncaught error").slice(0, 180),
        file: src,
        line: event.lineno || 0,
        col: event.colno || 0,
      },
      "error",
      "error",
    );
  });

  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason;
    track(
      "js_unhandled_rejection",
      {
        error_code: reason?.name || "UnhandledRejection",
        error_detail: String(reason?.message || reason || "Unhandled promise rejection").slice(0, 180),
      },
      "error",
      "error",
    );
  });

  // Wrap SpeechCapture.open so meeting/mic capture opens and failures are logged cleanly.
  if (window.SpeechCapture && typeof window.SpeechCapture.open === "function" && !window.SpeechCapture._telemetryWrapped) {
    const origOpen = window.SpeechCapture.open.bind(window.SpeechCapture);
    window.SpeechCapture.open = async (mode, onEnded, onLevel) => {
      try {
        const result = await origOpen(mode, onEnded, onLevel);
        track("capture_opened", {
          audio_source: mode || "microphone",
          mic_attached: result?.micAttached !== false,
        });
        return result;
      } catch (err) {
        track(
          "capture_error",
          {
            audio_source: mode || "microphone",
            error_code: err?.name || "CaptureError",
            error_detail: String(err?.message || err || "Capture failed").slice(0, 180),
          },
          "error",
          "error",
        );
        throw err;
      }
    };
    window.SpeechCapture._telemetryWrapped = true;
  }

  // Record session load context (no personal text).
  track("app_loaded", {
    mode: uiState.mode,
    theme: root.dataset.theme || "light",
    sidebar_collapsed: root.dataset.sidebarCollapsed === "1",
    viewport: isMobileLayout() ? "narrow" : "desktop",
    audio_source: audioSource ? audioSource.value : "microphone",
  });

  // Instrument high-signal user actions cleanly via existing controls & studio events.
  if (themeToggle) themeToggle.addEventListener("click", () => track("theme_toggle", { theme: root.dataset.theme || "light" }));
  if (collapseSidebarBtn) collapseSidebarBtn.addEventListener("click", () => track("sidebar_toggle", { collapsed: true }));
  if (expandSidebarBtn) expandSidebarBtn.addEventListener("click", () => track("sidebar_toggle", { collapsed: false }));
  if (newItemBtn) newItemBtn.addEventListener("click", () => track("new_item", { mode: uiState.mode }));
  if (openSpotlightBtn) openSpotlightBtn.addEventListener("click", () => track("spotlight_open", { trigger: "button" }));
  if (tabLiveFeed) tabLiveFeed.addEventListener("click", () => track("view_tab_switch", { tab: "feed" }));
  if (tabFullText) tabFullText.addEventListener("click", () => track("view_tab_switch", { tab: "full" }));
  if (tabAskMobile) tabAskMobile.addEventListener("click", () => track("view_tab_switch", { tab: "question" }));
  if (jumpLatestBtn) jumpLatestBtn.addEventListener("click", () => track("jump_to_latest", {}));
  if (catchUpBtn) catchUpBtn.addEventListener("click", () => track("catch_up_now", { chunk_index: uiState.chunkIndex }));
  if (audioSource) audioSource.addEventListener("change", () => track("audio_source_change", { audio_source: audioSource.value }));
  if (privateScope) privateScope.addEventListener("change", () => track("privacy_scope_toggle", { private: privateScope.checked }));
  if (questionContext) questionContext.addEventListener("change", () => track("question_context_toggle", { enabled: questionContext.checked }));
  if (clearAnchorBtn) clearAnchorBtn.addEventListener("click", () => track("question_anchor_clear", {}));
  const qModeEl = $("questionMode");
  if (qModeEl) qModeEl.addEventListener("change", () => track("question_mode_change", { question_mode: qModeEl.value }));
  const draftBtnEl = $("draftQuestion");
  if (draftBtnEl) {
    draftBtnEl.addEventListener("click", () =>
      track("question_draft_click", {
        has_anchor: Boolean(uiState.anchorChunkId),
        use_context: Boolean(questionContext && questionContext.checked),
        has_refine: Boolean(questionRefine && questionRefine.value.trim()),
      }),
    );
  }
  if (sendRefineBtn) {
    sendRefineBtn.addEventListener("click", () =>
      track("question_refine_submit", { has_anchor: Boolean(uiState.anchorChunkId), trigger: "button" }),
    );
  }
  if (questionRefine) {
    questionRefine.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing && questionRefine.value.trim()) {
        track("question_refine_submit", { has_anchor: Boolean(uiState.anchorChunkId), trigger: "enter" });
      }
    });
  }
  const copySuggEl = $("copySuggestion");
  if (copySuggEl) copySuggEl.addEventListener("click", () => track("question_copy", {}));
  const useQEl = $("useQuestion");
  if (useQEl) useQEl.addEventListener("click", () => track("question_edit_above", {}));

  const actionButtonMap = [
    ["discard", "record_discard"],
    ["copyNote", "copy_primary"],
    ["copyTranscriptPath", "copy_transcript_path"],
    ["retryTranscription", "retry_transcription"],
    ["retryCleanup", "retry_cleanup"],
    ["retryLecturePolish", "retry_polish"],
    ["recoverAudio", "recover_audio"],
  ];
  actionButtonMap.forEach(([id, actionName]) => {
    const node = $(id);
    if (node) node.addEventListener("click", () => track(actionName, { mode: uiState.mode }));
  });

  if (courseFilters) {
    courseFilters.addEventListener("click", (event) => {
      if (event.target.closest(".course-chip")) {
        track("course_filter_select", { filtered: Boolean(uiState.activeCourse) });
      }
    });
  }

  if (liveFeedList) {
    liveFeedList.addEventListener("click", (event) => {
      if (event.target.closest(".feed-ask-btn")) {
        track("question_anchor_toggle", { anchored: Boolean(uiState.anchorChunkId) });
      } else if (event.target.closest("#meetingSourceTip button")) {
        track("meeting_source_tip_clicked", {});
      }
    });
  }

  window.addEventListener("speech:mode", (event) => {
    track("mode_switch", { mode: event.detail?.mode || "lecture" });
  });

  window.addEventListener("speech:recording", (event) => {
    const nowRec = Boolean(event.detail?.recording);
    if (nowRec && !lastRecordingState) {
      lastRecordingStartedAt = Date.now();
      track("record_start", {
        mode: event.detail?.mode || uiState.mode,
        audio_source: audioSource ? audioSource.value : "microphone",
      });
    } else if (!nowRec && lastRecordingState) {
      const durationS = lastRecordingStartedAt ? Math.round((Date.now() - lastRecordingStartedAt) / 1000) : 0;
      track("record_stop", {
        mode: event.detail?.mode || uiState.mode,
        audio_source: audioSource ? audioSource.value : "microphone",
        duration_s: durationS,
      });
      lastRecordingStartedAt = 0;
    }
    lastRecordingState = nowRec;
  });

  window.addEventListener("speech:session", (event) => {
    const sid = event.detail?.session?.id || null;
    if (sid && sid !== lastTipSessionId && $("meetingSourceTip")) {
      lastTipSessionId = sid;
      track("meeting_source_tip_shown", { audio_source: audioSource ? audioSource.value : "microphone" }, "metric", "warning");
    }
  });

  const captureNoticeEl = $("captureNotice");
  if (captureNoticeEl) {
    let lastNoticeCode = "";
    const classifyCaptureNotice = (text) => {
      if (!text || text.startsWith("Course from Calendar")) return null;
      const low = text.toLowerCase();
      if (low.includes("history could not refresh")) return "history_refresh_failed";
      if (low.includes("meeting sharing ended")) return "meeting_share_ended";
      if (low.includes("audio backup failed")) return "audio_backup_failed";
      if (low.includes("setup failed")) return "capture_setup_failed";
      if (low.includes("unsaved") || low.includes("only in this tab")) return "unsaved_retention_notice";
      if (low.includes("recovery")) return "recovery_attention";
      return "capture_notice_other";
    };
    new MutationObserver(() => {
      const text = (captureNoticeEl.textContent || "").trim();
      const code = classifyCaptureNotice(text);
      if (!code || code === lastNoticeCode) return;
      lastNoticeCode = code;
      track(
        "capture_notice",
        { error_code: code },
        "error",
        "warning",
      );
    }).observe(captureNoticeEl, { childList: true, characterData: true, subtree: true });
  }

  /* ==================== QUESTION LIST (IDEAS) CONTROLLER ==================== */
  const qTabCraft = $("qTabCraft");
  const qTabIdeas = $("qTabIdeas");
  const qIdeasBadge = $("qIdeasBadge");
  const qCraftPanel = $("qCraftPanel");
  const qIdeasPanel = $("qIdeasPanel");
  const questionModeSelect = $("questionMode");
  const proposeIdeasBtn = $("proposeIdeasBtn");
  const proposeIdeasLabel = $("proposeIdeasLabel");
  const ideasAutoToggle = $("ideasAutoToggle");
  const ideasAutoPill = $("ideasAutoPill");
  const ideasStatus = $("ideasStatus");
  const ideasList = $("ideasList");

  const IDEAS_AUTO_MIN_MS = 5 * 60 * 1000;
  const IDEAS_AUTO_MIN_NEW_CHUNKS = 3;

  const ideasState = {
    panel: "craft",
    sessionId: null,
    ideas: [],
    updatedAt: null,
    chunkCount: 0,
    currentSpeechChunks: 0,
    hasNewTranscript: false,
    loading: false,
    autoEnabled: (() => {
      try { return localStorage.getItem("speech-ideas-auto") === "1"; } catch (_) { return false; }
    })(),
    lastAutoAttemptAt: 0,
  };

  function countSpeechChunks(session) {
    const chunks = Array.isArray(session?.chunks) ? session.chunks : [];
    let count = 0;
    for (const c of chunks) {
      if (!c.skip_merge && (c.raw_transcript || "").trim()) count += 1;
    }
    return count;
  }

  function formatShortClock(isoStr) {
    if (!isoStr) return "";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return "";
    return dt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  function setQuestionPanel(panel) {
    ideasState.panel = panel === "ideas" ? "ideas" : "craft";
    const isCraft = ideasState.panel === "craft";
    if (qTabCraft) {
      qTabCraft.classList.toggle("active", isCraft);
      qTabCraft.setAttribute("aria-selected", String(isCraft));
    }
    if (qTabIdeas) {
      qTabIdeas.classList.toggle("active", !isCraft);
      qTabIdeas.setAttribute("aria-selected", String(!isCraft));
    }
    if (qCraftPanel) qCraftPanel.hidden = !isCraft;
    if (qIdeasPanel) qIdeasPanel.hidden = isCraft;
    if (questionModeSelect) questionModeSelect.hidden = !isCraft;
  }

  function setIdeasStatus(msg, state = "idle") {
    if (!ideasStatus) return;
    ideasStatus.textContent = msg;
    ideasStatus.dataset.state = state;
  }

  function syncIdeasControls() {
    const sid = activeSessionId();
    const speechCount = ideasState.currentSpeechChunks;
    const newChunks = ideasState.updatedAt
      ? Math.max(0, speechCount - ideasState.chunkCount)
      : speechCount;
    const hasIdeas = ideasState.ideas.length > 0;
    const isPrivate = Boolean(uiState.session && uiState.session.privacy_scope === "private");

    if (qIdeasBadge) {
      if (hasIdeas) {
        qIdeasBadge.textContent = String(ideasState.ideas.length);
        qIdeasBadge.hidden = false;
      } else {
        qIdeasBadge.hidden = true;
      }
    }

    if (ideasAutoToggle) ideasAutoToggle.checked = ideasState.autoEnabled;
    if (ideasAutoPill) ideasAutoPill.classList.toggle("is-on", ideasState.autoEnabled);

    if (proposeIdeasBtn && proposeIdeasLabel) {
      proposeIdeasBtn.disabled = ideasState.loading || !sid || isPrivate || speechCount === 0;
      if (ideasState.loading) {
        proposeIdeasLabel.textContent = "Proposing…";
      } else if (!hasIdeas) {
        proposeIdeasLabel.textContent = "Propose questions";
      } else if (newChunks > 0 || ideasState.hasNewTranscript) {
        proposeIdeasLabel.textContent = newChunks > 0
          ? `Update ideas (${newChunks} new)`
          : "Update ideas";
      } else {
        proposeIdeasLabel.textContent = "New angles";
      }
    }

    if (!ideasState.loading && ideasStatus && ideasStatus.dataset.state !== "error") {
      if (!sid) {
        setIdeasStatus("Start or open a lecture to propose questions.");
      } else if (isPrivate) {
        setIdeasStatus("Private (local only) is on — cloud question proposals are paused.");
      } else if (speechCount === 0) {
        setIdeasStatus("Waiting for the first transcribed spoken segment.");
      } else if (ideasState.updatedAt) {
        const when = formatShortClock(ideasState.updatedAt);
        const tail = newChunks > 0
          ? ` · ${newChunks} new part${newChunks === 1 ? "" : "s"} since`
          : " · up to date with transcript";
        setIdeasStatus(`Updated ${when || "just now"}${tail}`);
      } else {
        setIdeasStatus(
          `${speechCount} spoken part${speechCount === 1 ? "" : "s"} ready · on-demand to save LLM credits.`,
        );
      }
    }
  }

  function applyIdeaToCraft(idea) {
    if (!idea || !idea.question) return;
    if (questionOut) {
      questionOut.value = idea.question;
      questionOut.dispatchEvent(new Event("input"));
    }
    if (suggestedQuestion && questionSuggestion) {
      const labelEl = $("suggestionLabel");
      if (labelEl) labelEl.textContent = "Ready to ask out loud";
      suggestedQuestion.textContent = idea.question;
      questionSuggestion.hidden = false;
      syncQuestionEmptyHint();
    }
    setQuestionPanel("craft");
    track("question_idea_use", { tag: idea.tag || "ask" });
    if (questionRefine) questionRefine.focus();
  }

  async function dismissIdea(idea) {
    const sid = activeSessionId();
    if (!sid || !idea?.id) return;
    ideasState.ideas = ideasState.ideas.filter((item) => item.id !== idea.id);
    renderIdeasList();
    syncIdeasControls();
    track("question_idea_dismiss", { tag: idea.tag || "ask" });
    try {
      const res = await fetch(
        `/api/sessions/${encodeURIComponent(sid)}/question-ideas/${encodeURIComponent(idea.id)}`,
        { method: "DELETE" },
      );
      if (res.ok) {
        const data = await res.json();
        if (activeSessionId() === sid) {
          applyIdeasPayload(sid, data);
        }
      }
    } catch (_) {}
  }

  function renderIdeasList() {
    if (!ideasList) return;
    ideasList.replaceChildren();
    if (!ideasState.ideas.length) {
      const empty = document.createElement("div");
      empty.className = "q-empty-cue";
      empty.innerHTML =
        "Too many thoughts at once? Click <strong>Propose questions</strong> to get 3–4 sharp, speakable questions from what was just discussed.";
      ideasList.appendChild(empty);
      return;
    }

    ideasState.ideas.forEach((idea) => {
      const card = document.createElement("article");
      card.className = "idea-card";
      card.tabIndex = 0;

      const head = document.createElement("div");
      head.className = "idea-card-head";

      const tag = document.createElement("span");
      tag.className = "idea-tag";
      tag.textContent = idea.tag || "Ask";
      head.appendChild(tag);

      const dismissBtn = document.createElement("button");
      dismissBtn.type = "button";
      dismissBtn.className = "idea-dismiss";
      dismissBtn.textContent = "×";
      dismissBtn.title = "Dismiss (already answered or not needed)";
      dismissBtn.setAttribute("aria-label", "Dismiss question idea");
      dismissBtn.addEventListener("click", (event) => {
        event.stopPropagation();
        dismissIdea(idea);
      });
      head.appendChild(dismissBtn);

      const qEl = document.createElement("p");
      qEl.className = "idea-question";
      qEl.textContent = idea.question || "";

      card.appendChild(head);
      card.appendChild(qEl);

      if (idea.why) {
        const whyEl = document.createElement("p");
        whyEl.className = "idea-why";
        whyEl.textContent = idea.why;
        card.appendChild(whyEl);
      }

      const foot = document.createElement("div");
      foot.className = "idea-foot";
      const useLink = document.createElement("span");
      useLink.className = "idea-use-link";
      useLink.textContent = "Use & refine →";
      foot.appendChild(useLink);
      card.appendChild(foot);

      card.addEventListener("click", () => applyIdeaToCraft(idea));
      card.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          applyIdeaToCraft(idea);
        }
      });

      ideasList.appendChild(card);
    });
  }

  function applyIdeasPayload(sid, data) {
    ideasState.sessionId = sid;
    ideasState.ideas = Array.isArray(data?.ideas) ? data.ideas : [];
    ideasState.updatedAt = data?.updated_at || null;
    ideasState.chunkCount = Number(data?.chunk_count || 0);
    if (typeof data?.current_speech_chunks === "number") {
      ideasState.currentSpeechChunks = data.current_speech_chunks;
    }
    ideasState.hasNewTranscript = Boolean(data?.has_new_transcript);
    renderIdeasList();
    syncIdeasControls();
  }

  async function loadCachedIdeas(sid) {
    if (!sid) {
      applyIdeasPayload(null, { ideas: [], current_speech_chunks: 0 });
      return;
    }
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(sid)}/question-ideas`, {
        cache: "no-store",
      });
      if (!res.ok || activeSessionId() !== sid) return;
      const data = await res.json();
      applyIdeasPayload(sid, data);
    } catch (_) {}
  }

  async function requestQuestionIdeas(trigger = "manual", force = false) {
    const sid = activeSessionId();
    if (!sid || ideasState.loading) return;
    ideasState.loading = true;
    setIdeasStatus(
      trigger === "auto"
        ? "Updating question ideas from new transcript…"
        : "Proposing sharp questions from this session…",
      "loading",
    );
    syncIdeasControls();
    track("question_ideas_trigger", { trigger, force });
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(sid)}/question-ideas`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ trigger, force, count: 4 }),
      });
      const data = await res.json().catch(() => ({}));
      if (activeSessionId() !== sid) return;
      if (!res.ok) {
        const msg = typeof data?.detail === "string" ? data.detail : "Could not propose questions right now.";
        setIdeasStatus(msg, "error");
        return;
      }
      ideasState.lastAutoAttemptAt = Date.now();
      setIdeasStatus("", "idle");
      applyIdeasPayload(sid, data);
    } catch (_) {
      if (activeSessionId() === sid) {
        setIdeasStatus("Could not reach the question helper. Try again when ready.", "error");
      }
    } finally {
      ideasState.loading = false;
      syncIdeasControls();
    }
  }

  function maybeAutoRefreshIdeas(session) {
    if (!ideasState.autoEnabled || ideasState.loading || !uiState.recording) return;
    if (!session || !session.id || session.privacy_scope === "private") return;
    const speechCount = countSpeechChunks(session);
    const newChunks = ideasState.updatedAt
      ? Math.max(0, speechCount - ideasState.chunkCount)
      : speechCount;
    if (newChunks < IDEAS_AUTO_MIN_NEW_CHUNKS) return;
    const lastMs = ideasState.updatedAt
      ? new Date(ideasState.updatedAt).getTime()
      : ideasState.lastAutoAttemptAt;
    if (lastMs && Date.now() - lastMs < IDEAS_AUTO_MIN_MS) return;
    ideasState.lastAutoAttemptAt = Date.now();
    requestQuestionIdeas("auto", false);
  }

  if (qTabCraft) {
    qTabCraft.addEventListener("click", () => {
      setQuestionPanel("craft");
      track("question_panel_tab", { tab: "craft" });
    });
  }
  if (qTabIdeas) {
    qTabIdeas.addEventListener("click", () => {
      setQuestionPanel("ideas");
      track("question_panel_tab", { tab: "ideas" });
      const sid = activeSessionId();
      if (sid && ideasState.sessionId !== sid) loadCachedIdeas(sid);
      syncIdeasControls();
    });
  }
  if (proposeIdeasBtn) {
    proposeIdeasBtn.addEventListener("click", () => {
      const hasIdeas = ideasState.ideas.length > 0;
      const newChunks = ideasState.updatedAt
        ? Math.max(0, ideasState.currentSpeechChunks - ideasState.chunkCount)
        : ideasState.currentSpeechChunks;
      const force = hasIdeas && newChunks === 0 && !ideasState.hasNewTranscript;
      requestQuestionIdeas("manual", force);
    });
  }
  if (ideasAutoToggle) {
    ideasAutoToggle.checked = ideasState.autoEnabled;
    ideasAutoToggle.addEventListener("change", () => {
      ideasState.autoEnabled = ideasAutoToggle.checked;
      try {
        localStorage.setItem("speech-ideas-auto", ideasState.autoEnabled ? "1" : "0");
      } catch (_) {}
      syncIdeasControls();
      track("question_ideas_auto_toggle", { enabled: ideasState.autoEnabled });
      if (ideasState.autoEnabled && uiState.session) {
        maybeAutoRefreshIdeas(uiState.session);
      }
    });
  }
  window.addEventListener("speech:question-panel", (event) => {
    setQuestionPanel(event.detail?.panel || "craft");
  });
  window.addEventListener("speech:session", (event) => {
    const session = event.detail?.session || null;
    const seed = Boolean(event.detail?.seed);
    const sid = session?.id || null;
    ideasState.currentSpeechChunks = countSpeechChunks(session);
    if (!sid) {
      applyIdeasPayload(null, { ideas: [], current_speech_chunks: 0 });
      return;
    }
    if (seed || ideasState.sessionId !== sid) {
      ideasState.sessionId = sid;
      if (ideasStatus) ideasStatus.dataset.state = "idle";
      loadCachedIdeas(sid);
    } else {
      syncIdeasControls();
      maybeAutoRefreshIdeas(session);
    }
  });
  if (privateScope) {
    privateScope.addEventListener("change", syncIdeasControls);
  }
  syncIdeasControls();
})();
