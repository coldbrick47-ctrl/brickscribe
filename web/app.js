/* Brickscribe frontend. Vanilla JS, no build step, no external dependencies. */

(() => {
  "use strict";

  const STORAGE_TIMESTAMPS = "brickscribe.timestamps";
  const STORAGE_LAST = "brickscribe.lastTranscript";
  const PARAGRAPH_WORDS = 45;
  const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const state = {
    transcript: null,
    timestamps: true,
    library: [],
    busy: false,
  };

  const els = {
    form: document.getElementById("fetchForm"),
    urlInput: document.getElementById("urlInput"),
    pasteBtn: document.getElementById("pasteBtn"),
    fetchBtn: document.getElementById("fetchBtn"),
    fetchLabel: document.getElementById("fetchLabel"),
    errorBox: document.getElementById("errorBox"),
    errorTitle: document.getElementById("errorTitle"),
    errorText: document.getElementById("errorText"),
    errorClose: document.getElementById("errorClose"),
    loadingCard: document.getElementById("loadingCard"),
    panel: document.getElementById("transcriptPanel"),
    thumbWrap: document.getElementById("thumbWrap"),
    thumb: document.getElementById("videoThumb"),
    title: document.getElementById("videoTitle"),
    channel: document.getElementById("videoChannel"),
    watchLink: document.getElementById("watchLink"),
    chipLanguage: document.getElementById("chipLanguage"),
    chipType: document.getElementById("chipType"),
    chipLength: document.getElementById("chipLength"),
    tsToggle: document.getElementById("tsToggle"),
    copyBtn: document.getElementById("copyBtn"),
    copyLabel: document.getElementById("copyLabel"),
    downloadBtn: document.getElementById("downloadBtn"),
    body: document.getElementById("transcriptBody"),
    libraryList: document.getElementById("libraryList"),
    libraryEmpty: document.getElementById("libraryEmpty"),
    libraryCount: document.getElementById("libraryCount"),
    toast: document.getElementById("toast"),
  };

  class ApiError extends Error {
    constructor(message, code) {
      super(message);
      this.code = code || "unknown";
    }
  }

  // ---------------------------------------------------------------- //
  // Small helpers
  // ---------------------------------------------------------------- //

  function formatTimestamp(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = String(total % 60).padStart(2, "0");
    if (hours > 0) {
      return `${hours}:${String(minutes).padStart(2, "0")}:${secs}`;
    }
    return `${minutes}:${secs}`;
  }

  function formatDuration(seconds) {
    return formatTimestamp(seconds);
  }

  function formatDate(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  function watchUrl(videoId) {
    return `https://www.youtube.com/watch?v=${videoId}`;
  }

  function countWords(text) {
    return text.split(/\s+/).filter(Boolean).length;
  }

  function groupParagraphs(segments) {
    const paragraphs = [];
    let current = [];
    let words = 0;
    for (const segment of segments) {
      current.push(segment.text);
      words += countWords(segment.text);
      const sentenceEnd = /[.!?…]["')\]]?$/.test(segment.text);
      if (words >= PARAGRAPH_WORDS && sentenceEnd) {
        paragraphs.push(current.join(" "));
        current = [];
        words = 0;
      }
    }
    if (current.length) paragraphs.push(current.join(" "));
    return paragraphs;
  }

  let toastTimer = null;
  function toast(message) {
    els.toast.textContent = message;
    els.toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => {
      els.toast.classList.remove("is-visible");
    }, 2400);
  }

  function scrollToElement(element) {
    element.scrollIntoView({
      behavior: REDUCED_MOTION ? "auto" : "smooth",
      block: "start",
    });
  }

  // ---------------------------------------------------------------- //
  // Errors
  // ---------------------------------------------------------------- //

  const ERROR_TITLES = {
    offline: "No internet connection",
    invalid_url: "That link does not look right",
    no_captions: "No captions on this video",
    video_unavailable: "This video is not available",
    blocked: "YouTube blocked the request",
    fetch_failed: "Could not get the transcript",
    rate_limited: "Free transcript service is over its limit",
    service_unavailable: "Free transcript service is not available",
  };

  function showError(message, code) {
    els.errorTitle.textContent = ERROR_TITLES[code] || "Could not get the transcript";
    els.errorText.textContent = message;
    els.errorBox.hidden = false;
    els.errorBox.scrollIntoView({
      behavior: REDUCED_MOTION ? "auto" : "smooth",
      block: "center",
    });
  }

  function hideError() {
    els.errorBox.hidden = true;
  }

  // ---------------------------------------------------------------- //
  // Transcript view
  // ---------------------------------------------------------------- //

  function setBusy(busy) {
    state.busy = busy;
    els.fetchBtn.disabled = busy;
    els.fetchBtn.classList.toggle("is-busy", busy);
    els.fetchLabel.textContent = busy ? "Getting transcript…" : "Get transcript";
    els.loadingCard.hidden = !busy;
  }

  function setThumbnail(url, altText) {
    els.thumbWrap.classList.remove("is-empty");
    els.thumb.style.visibility = "";
    els.thumb.alt = altText || "";
    els.thumb.onerror = () => {
      els.thumb.style.visibility = "hidden";
    };
    els.thumb.src = url || "";
  }

  function showTranscript(transcript) {
    state.transcript = transcript;

    els.title.textContent = transcript.title;
    els.channel.textContent = transcript.channel ? `by ${transcript.channel}` : "";
    els.watchLink.href = transcript.url || watchUrl(transcript.videoId);
    setThumbnail(transcript.thumbnailUrl, "");
    els.chipLanguage.textContent = transcript.languageName || "";
    els.chipType.textContent = transcript.isAutoGenerated ? "Auto captions" : "Written captions";
    const words = Number(transcript.wordCount || 0);
    els.chipLength.textContent = `${formatDuration(transcript.duration)} · ${words.toLocaleString("en-US")} words`;

    updateDownloadLink();
    renderTranscript();
    renderLibrary();
    els.panel.hidden = false;
  }

  function renderTranscript() {
    const transcript = state.transcript;
    els.body.replaceChildren();
    if (!transcript) return;

    if (state.timestamps) {
      const list = document.createElement("ol");
      list.className = "segments";
      list.setAttribute("aria-label", "Transcript with timestamps");
      for (const segment of transcript.segments) {
        const item = document.createElement("li");
        item.className = "seg";

        const link = document.createElement("a");
        link.className = "ts";
        link.href = `${watchUrl(transcript.videoId)}&t=${Math.floor(segment.start)}s`;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = formatTimestamp(segment.start);
        link.setAttribute("aria-label", `Open video at ${formatTimestamp(segment.start)}`);

        const text = document.createElement("span");
        text.className = "seg-text";
        text.textContent = segment.text;

        item.append(link, text);
        list.append(item);
      }
      els.body.append(list);
    } else {
      const wrap = document.createElement("div");
      wrap.setAttribute("aria-label", "Transcript text");
      for (const paragraph of groupParagraphs(transcript.segments)) {
        const p = document.createElement("p");
        p.textContent = paragraph;
        wrap.append(p);
      }
      els.body.append(wrap);
    }

    els.body.classList.remove("swap");
    void els.body.offsetWidth;
    els.body.classList.add("swap");
  }

  function buildPlainText(withTimestamps) {
    const transcript = state.transcript;
    if (!transcript) return "";
    const header = `${transcript.title}\n${transcript.url || watchUrl(transcript.videoId)}\n\n`;
    if (withTimestamps) {
      const lines = transcript.segments.map(
        (segment) => `[${formatTimestamp(segment.start)}] ${segment.text}`
      );
      return header + lines.join("\n") + "\n";
    }
    return header + groupParagraphs(transcript.segments).join("\n\n") + "\n";
  }

  // The Download control is a real link to a server endpoint that sends the
  // file with Content-Disposition: attachment, so desktop browsers save it.
  // Phones use the native share sheet instead: the browser inside some apps
  // ignores download links, but the share sheet can always "Save to Files".
  function downloadUrl(transcript, withTimestamps) {
    return `/api/transcripts/${encodeURIComponent(transcript.id)}/download?timestamps=${withTimestamps ? "1" : "0"}`;
  }

  function updateDownloadLink() {
    const transcript = state.transcript;
    els.downloadBtn.setAttribute("href", transcript ? downloadUrl(transcript, state.timestamps) : "#");
  }

  function slugify(title) {
    const slug = (title || "")
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 60)
      .replace(/-+$/g, "");
    return slug || "transcript";
  }

  function filenameFor(transcript, withTimestamps) {
    return `${slugify(transcript.title)}${withTimestamps ? "-with-timestamps" : ""}.txt`;
  }

  function isMobileTouch() {
    const ua = navigator.userAgent || "";
    if (/iPad|iPhone|iPod|Android/i.test(ua)) return true;
    return navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
  }

  function canShareFile(filename) {
    if (!isMobileTouch()) return false;
    if (typeof navigator.share !== "function" || typeof navigator.canShare !== "function") return false;
    try {
      const probe = new File(["test"], filename, { type: "text/plain" });
      return navigator.canShare({ files: [probe] });
    } catch (error) {
      return false;
    }
  }

  async function handleDownloadClick(event) {
    if (!state.transcript) {
      event.preventDefault();
      return;
    }
    const filename = filenameFor(state.transcript, state.timestamps);
    if (!canShareFile(filename)) {
      // Desktop and browsers without file sharing: use the attachment link.
      toast("Download started");
      return;
    }
    event.preventDefault();
    const text = buildPlainText(state.timestamps);
    try {
      const file = new File([text], filename, { type: "text/plain" });
      await navigator.share({ files: [file], title: filename });
      toast("File saved or shared");
    } catch (error) {
      if (error && error.name === "AbortError") return; // The user closed the share sheet.
      openDownloadFallback(filename);
    }
  }

  function openDownloadFallback(filename) {
    const link = document.createElement("a");
    link.href = downloadUrl(state.transcript, state.timestamps);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    toast("If no file opens, use the browser menu and pick Open in Safari, or tap Copy.");
  }

  // ---------------------------------------------------------------- //
  // Actions: fetch, copy, download, toggle
  // ---------------------------------------------------------------- //

  async function requestTranscript(url) {
    let response;
    try {
      response = await fetch("/api/transcripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
    } catch (error) {
      throw new ApiError("Could not reach the app. Check that it is running, then try again.", "fetch_failed");
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      const info = (data && data.error) || {};
      throw new ApiError(info.message || "Something went wrong. Please try again.", info.code);
    }
    return data;
  }

  async function handleFetch(event) {
    if (event) event.preventDefault();
    if (state.busy) return;

    const url = els.urlInput.value.trim();
    if (!url) {
      showError("Paste a YouTube link in the box first.", "invalid_url");
      els.urlInput.focus();
      return;
    }

    hideError();
    setBusy(true);
    els.loadingCard.scrollIntoView({
      behavior: REDUCED_MOTION ? "auto" : "smooth",
      block: "nearest",
    });

    try {
      const transcript = await requestTranscript(url);
      els.urlInput.value = "";
      try {
        localStorage.setItem(STORAGE_LAST, transcript.id);
      } catch (error) { /* private mode */ }
      showTranscript(transcript);
      await refreshLibrary();
      scrollToElement(els.panel);
    } catch (error) {
      const code = error instanceof ApiError ? error.code : "fetch_failed";
      const message = error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
      showError(message, code);
    } finally {
      setBusy(false);
    }
  }

  function legacyCopy(text) {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "0";
    area.style.left = "0";
    area.style.opacity = "0";
    area.style.fontSize = "16px";
    document.body.appendChild(area);
    area.focus();
    area.select();
    area.setSelectionRange(0, text.length);
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (error) {
      ok = false;
    }
    area.remove();
    if (!ok) throw new Error("copy failed");
  }

  function markCopied() {
    els.copyBtn.classList.add("is-done");
    els.copyLabel.textContent = "Copied";
    window.setTimeout(() => {
      els.copyBtn.classList.remove("is-done");
      els.copyLabel.textContent = "Copy";
    }, 1800);
  }

  async function handleCopy() {
    if (!state.transcript) return;
    const text = buildPlainText(state.timestamps);
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        legacyCopy(text);
      }
      markCopied();
      toast("Transcript copied");
    } catch (error) {
      try {
        legacyCopy(text);
        markCopied();
        toast("Transcript copied");
      } catch (fallbackError) {
        toast("Could not copy. Select the text and copy it by hand.");
      }
    }
  }

  function handleToggle() {
    state.timestamps = els.tsToggle.checked;
    try {
      localStorage.setItem(STORAGE_TIMESTAMPS, state.timestamps ? "1" : "0");
    } catch (error) { /* private mode */ }
    updateDownloadLink();
    renderTranscript();
  }

  async function handlePaste() {
    if (!navigator.clipboard || !navigator.clipboard.readText) {
      els.urlInput.focus();
      toast("Press and hold the link box, then tap Paste.");
      return;
    }
    try {
      const text = await navigator.clipboard.readText();
      if (text && text.trim()) {
        els.urlInput.value = text.trim();
        hideError();
        els.urlInput.focus();
      } else {
        toast("Your clipboard is empty. Copy a YouTube link first.");
      }
    } catch (error) {
      els.urlInput.focus();
      toast("Press and hold the link box, then tap Paste.");
    }
  }

  // ---------------------------------------------------------------- //
  // Library
  // ---------------------------------------------------------------- //

  async function refreshLibrary() {
    try {
      const response = await fetch("/api/transcripts");
      if (!response.ok) throw new Error("bad status");
      const data = await response.json();
      state.library = Array.isArray(data.items) ? data.items : [];
    } catch (error) {
      // Keep whatever list we already have. Opening a saved item will show the error.
    }
    renderLibrary();
  }

  function renderLibrary() {
    els.libraryList.replaceChildren();
    const items = state.library;
    els.libraryEmpty.hidden = items.length > 0;
    els.libraryCount.textContent = items.length ? `${items.length} saved` : "";

    for (const item of items) {
      const li = document.createElement("li");
      li.className = "lib-item";
      if (state.transcript && state.transcript.id === item.id) {
        li.classList.add("is-active");
      }

      const open = document.createElement("button");
      open.type = "button";
      open.className = "lib-open";
      open.addEventListener("click", () => openSaved(item.id));

      const img = document.createElement("img");
      img.className = "lib-thumb";
      img.alt = "";
      img.width = 64;
      img.height = 36;
      img.loading = "lazy";
      img.referrerPolicy = "no-referrer";
      img.onerror = () => img.classList.add("is-empty");
      if (item.thumbnailUrl) img.src = item.thumbnailUrl;

      const textWrap = document.createElement("span");
      textWrap.className = "lib-text";

      const title = document.createElement("span");
      title.className = "lib-title";
      title.textContent = item.title;

      const meta = document.createElement("span");
      meta.className = "lib-meta";
      const bits = [formatDate(item.updatedAt)];
      bits.push(`${Number(item.wordCount || 0).toLocaleString("en-US")} words`);
      meta.textContent = bits.filter(Boolean).join(" · ");

      textWrap.append(title, meta);
      open.append(img, textWrap);

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "icon-btn lib-delete";
      remove.setAttribute("aria-label", `Delete saved transcript: ${item.title}`);
      remove.title = "Delete";
      remove.innerHTML =
        '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M4 7h16" /><path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />' +
        '<path d="M6.5 7l.8 12a1.5 1.5 0 0 0 1.5 1.4h6.4a1.5 1.5 0 0 0 1.5-1.4l.8-12" /></svg>';
      remove.addEventListener("click", () => deleteSaved(item));

      li.append(open, remove);
      els.libraryList.append(li);
    }
  }

  async function openSaved(id, options = {}) {
    const { scroll = true, silent = false } = options;
    hideError();
    try {
      const response = await fetch(`/api/transcripts/${encodeURIComponent(id)}`);
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        const info = (data && data.error) || {};
        throw new ApiError(info.message || "Could not open that saved transcript.", info.code);
      }
      try {
        localStorage.setItem(STORAGE_LAST, data.id);
      } catch (error) { /* private mode */ }
      showTranscript(data);
      if (scroll) scrollToElement(els.panel);
    } catch (error) {
      if (silent) return;
      const message = error instanceof ApiError ? error.message : "Could not open that saved transcript.";
      showError(message, "fetch_failed");
      refreshLibrary();
    }
  }

  async function deleteSaved(item) {
    const ok = window.confirm(`Delete the saved transcript for "${item.title}"?`);
    if (!ok) return;
    try {
      const response = await fetch(`/api/transcripts/${encodeURIComponent(item.id)}`, {
        method: "DELETE",
      });
      if (!response.ok && response.status !== 404) {
        throw new Error("delete failed");
      }
      if (state.transcript && state.transcript.id === item.id) {
        state.transcript = null;
        els.panel.hidden = true;
        try {
          localStorage.removeItem(STORAGE_LAST);
        } catch (error) { /* private mode */ }
      }
      toast("Saved transcript deleted");
      await refreshLibrary();
    } catch (error) {
      toast("Could not delete. Please try again.");
    }
  }

  // ---------------------------------------------------------------- //
  // Init
  // ---------------------------------------------------------------- //

  function init() {
    try {
      const saved = localStorage.getItem(STORAGE_TIMESTAMPS);
      state.timestamps = saved !== "0";
    } catch (error) {
      state.timestamps = true;
    }
    els.tsToggle.checked = state.timestamps;

    els.form.addEventListener("submit", handleFetch);
    els.pasteBtn.addEventListener("click", handlePaste);
    els.copyBtn.addEventListener("click", handleCopy);
    els.downloadBtn.addEventListener("click", handleDownloadClick);
    els.tsToggle.addEventListener("change", handleToggle);
    els.errorClose.addEventListener("click", hideError);
    els.urlInput.addEventListener("input", () => {
      if (!els.errorBox.hidden) hideError();
    });

    refreshLibrary().then(async () => {
      let last = null;
      try {
        last = localStorage.getItem(STORAGE_LAST);
      } catch (error) {
        last = null;
      }
      if (last && state.library.some((item) => item.id === last)) {
        await openSaved(last, { scroll: false, silent: true });
      }
    });
  }

  init();
})();
