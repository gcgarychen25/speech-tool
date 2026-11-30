/* Progressive studio UI polish: theme toggle, ⌘K search, and live recording frame.
 * Strictly decoupled from app.js recording/recovery state. */
(function () {
  const root = document.documentElement;
  const themeBtn = document.getElementById("themeToggle");
  const composer = document.getElementById("composerShell");
  const recordBtn = document.getElementById("record");
  const liveLabel = document.getElementById("liveBadgeLabel");
  const privateBox = document.getElementById("privateScope");
  const privatePill = document.getElementById("privateScopePill");
  const searchInput = document.getElementById("historySearch");
  const resultsPanel = document.getElementById("searchResultsPanel");
  const historyEl = document.getElementById("history");

  function effectiveTheme() {
    if (root.dataset.theme === "dark" || root.dataset.theme === "light") {
      return root.dataset.theme;
    }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  function updateThemeIcon() {
    if (!themeBtn) return;
    const isDark = effectiveTheme() === "dark";
    themeBtn.title = isDark ? "Switch to light paper theme" : "Switch to dark studio theme";
    themeBtn.setAttribute("aria-label", themeBtn.title);
    themeBtn.innerHTML = isDark
      ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
      : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
  }

  if (themeBtn) {
    updateThemeIcon();
    themeBtn.addEventListener("click", () => {
      const next = effectiveTheme() === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try { localStorage.setItem("speech-theme", next); } catch (_) {}
      updateThemeIcon();
    });
  }

  // Sync subtle live recording glow & badge without touching app.js internals.
  function syncLiveChrome() {
    if (!composer || !recordBtn) return;
    const live = recordBtn.classList.contains("live");
    composer.classList.toggle("is-recording", live);
    if (liveLabel) {
      liveLabel.textContent = live ? "Recording live" : "Local ready";
    }
  }
  if (recordBtn && typeof MutationObserver !== "undefined") {
    new MutationObserver(syncLiveChrome).observe(recordBtn, {
      attributes: true,
      attributeFilter: ["class"],
    });
    syncLiveChrome();
  }

  // Keep privacy pill visual state synced for browsers without :has()
  function syncPrivatePill() {
    if (privatePill && privateBox) {
      privatePill.classList.toggle("is-private", Boolean(privateBox.checked));
    }
  }
  if (privateBox) {
    privateBox.addEventListener("change", syncPrivatePill);
    syncPrivatePill();
  }

  // Instant sidebar filter + Enter for full FTS5 /api/context/search
  function filterSidebarRows() {
    if (!searchInput || !historyEl) return;
    const needle = searchInput.value.trim().toLowerCase();
    for (const row of historyEl.querySelectorAll(".hist")) {
      row.hidden = Boolean(needle && !row.textContent.toLowerCase().includes(needle));
    }
  }

  async function runContextSearch() {
    if (!searchInput || !resultsPanel) return;
    const q = searchInput.value.trim();
    if (!q) {
      resultsPanel.hidden = true;
      resultsPanel.innerHTML = "";
      return;
    }
    try {
      const res = await fetch(`/api/context/search?q=${encodeURIComponent(q)}&limit=6`);
      if (!res.ok) return;
      const data = await res.json();
      const hits = Array.isArray(data.results) ? data.results : [];
      resultsPanel.innerHTML = "";
      if (!hits.length) {
        const empty = document.createElement("p");
        empty.className = "empty";
        empty.style.padding = "8px";
        empty.style.margin = "0";
        empty.textContent = "No matching transcripts or notes.";
        resultsPanel.appendChild(empty);
        resultsPanel.hidden = false;
        return;
      }
      for (const hit of hits) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "search-hit";
        const head = document.createElement("span");
        head.className = "search-hit-title";
        const title = document.createElement("span");
        title.textContent = hit.title || hit.source_id || "Untitled";
        const kind = document.createElement("span");
        kind.className = "search-hit-kind";
        kind.textContent = hit.source_kind === "session" ? "Lecture" : (hit.source_kind || "Context");
        head.append(title, kind);
        const snippet = document.createElement("span");
        snippet.className = "search-hit-snippet";
        snippet.textContent = hit.snippet || "";
        btn.append(head, snippet);
        btn.addEventListener("click", () => {
          resultsPanel.hidden = true;
          searchInput.value = "";
          filterSidebarRows();
          if (typeof selectItem === "function" && (hit.source_kind === "session" || hit.source_kind === "note")) {
            selectItem(hit.source_kind, hit.source_id);
          }
        });
        resultsPanel.appendChild(btn);
      }
      resultsPanel.hidden = false;
    } catch (_) {}
  }

  if (searchInput) {
    searchInput.addEventListener("input", () => {
      filterSidebarRows();
      if (!searchInput.value.trim() && resultsPanel) {
        resultsPanel.hidden = true;
        resultsPanel.innerHTML = "";
      }
    });
    searchInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        runContextSearch();
      } else if (event.key === "Escape") {
        searchInput.value = "";
        filterSidebarRows();
        if (resultsPanel) {
          resultsPanel.hidden = true;
          resultsPanel.innerHTML = "";
        }
        searchInput.blur();
      }
    });
    // Re-apply active filter when app.js re-renders the history list.
    if (historyEl && typeof MutationObserver !== "undefined") {
      new MutationObserver(filterSidebarRows).observe(historyEl, { childList: true });
    }
    window.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchInput.focus();
        searchInput.select();
      }
    });
  }
})();
