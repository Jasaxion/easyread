/* QiReader RSS 阅读工作区：按需流式阅读，用户显式点击时单篇归档至 EasyRead 文献库。 */
window.PR = window.PR || {};
(function (PR) {
  "use strict";

  const PREFS_KEY = "easyread-qireader-prefs";
  const SNAP_KEY = "easyread-qireader-snap";
  const IDB_NAME = "easyread-qireader-cache";
  const MAX_RSS_CACHE = 600;
  const MAX_FULLTEXT_CACHE = 120;
  const MAX_STREAM_CACHE = 50;
  const MAX_PERSIST_STREAMS = 16;
  const MAX_PERSIST_STREAM_ENTRIES = 60;
  const MAX_PERSIST_BODIES = 40;
  const MAX_PERSIST_SINGLE_BODY_BYTES = 120 * 1024;
  const MAX_PERSIST_BODY_BYTES = 2 * 1024 * 1024;
  const DEFAULT_PREFS = {
    fontSize: 17,
    lineHeight: 1.8,
    width: 740,
    font: "sans",
    autoRead: true,
    hideFeeds: false,
    hideList: false,
    collapsedFolders: {},
  };

  function createRecentCache(backend) {
    let opening = null;
    const hasIdb = Boolean(backend) || typeof indexedDB !== "undefined";
    const utf8Bytes = (text) => {
      const s = String(text || "");
      if (typeof Blob !== "undefined") return new Blob([s]).size;
      return s.length * 2;
    };
    const compactEntry = (e) => ({
      id: e.id,
      title: e.title || "",
      summary: String(e.summary || "").slice(0, 220),
      url: e.url || "",
      author: e.author || "",
      publishedAt: e.publishedAt || "",
      crawledAt: e.crawledAt || "",
      timestamp: e.timestamp || "",
      unread: Boolean(e.unread),
      tagIds: Array.isArray(e.tagIds) ? e.tagIds.slice(0, 8) : [],
      isSaved: Boolean(e.isSaved),
      subscriptionId: e.subscriptionId || "",
      feedId: e.feedId || "",
      feedTitle: e.feedTitle || "",
      savedPaperId: e.savedPaperId || "",
      attachments: [],
    });

    function openDb() {
      if (backend) return Promise.resolve(backend);
      if (typeof indexedDB === "undefined") return Promise.resolve(null);
      if (!opening) {
        opening = new Promise((resolve) => {
          try {
            const req = indexedDB.open(IDB_NAME, 1);
            req.onupgradeneeded = () => {
              const db = req.result;
              if (!db.objectStoreNames.contains("streams")) db.createObjectStore("streams", { keyPath: "key" });
              if (!db.objectStoreNames.contains("bodies")) db.createObjectStore("bodies", { keyPath: "id" });
            };
            req.onsuccess = () => resolve(req.result);
            req.onerror = () => { opening = null; resolve(null); };
          } catch (_) {
            opening = null;
            resolve(null);
          }
        });
      }
      return opening;
    }

    async function run(storeName, mode, fn) {
      if (!hasIdb) return null;
      const db = await openDb();
      if (!db) return null;
      if (backend) return fn(backend[storeName]);
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(storeName, mode);
          const req = fn(tx.objectStore(storeName));
          tx.oncomplete = () => resolve(req && "result" in req ? req.result : null);
          tx.onerror = tx.onabort = () => resolve(null);
        } catch (_) {
          resolve(null);
        }
      });
    }

    async function getAll(storeName) {
      if (backend) return Array.from(backend[storeName].values());
      const res = await run(storeName, "readonly", (s) => s.getAll());
      return Array.isArray(res) ? res : [];
    }

    async function getOne(storeName, key) {
      if (backend) return backend[storeName].get(key) || null;
      return (await run(storeName, "readonly", (s) => s.get(key))) || null;
    }

    async function putOne(storeName, record) {
      if (backend) {
        backend[storeName].set(storeName === "streams" ? record.key : record.id, record);
        return;
      }
      await run(storeName, "readwrite", (s) => s.put(record));
    }

    async function delOne(storeName, key) {
      if (backend) {
        backend[storeName].delete(key);
        return;
      }
      await run(storeName, "readwrite", (s) => s.delete(key));
    }

    async function getStream(key) {
      const rec = await getOne("streams", key);
      if (!rec || !Array.isArray(rec.entries)) return null;
      return { entries: rec.entries.slice(), end: Boolean(rec.end), at: rec.at || 0 };
    }

    async function putStream(key, entries, end) {
      if (!hasIdb || !key || !Array.isArray(entries)) return;
      const sliced = entries.slice(0, MAX_PERSIST_STREAM_ENTRIES).map(compactEntry);
      const record = {
        key,
        at: Date.now(),
        end: Boolean(end) && entries.length <= MAX_PERSIST_STREAM_ENTRIES,
        entries: sliced,
      };
      await putOne("streams", record);
      const all = await getAll("streams");
      if (all.length > MAX_PERSIST_STREAMS) {
        all.sort((a, b) => (a.at || 0) - (b.at || 0));
        for (const stale of all.slice(0, all.length - MAX_PERSIST_STREAMS)) {
          await delOne("streams", stale.key);
        }
      }
    }

    async function getBody(entryId) {
      const rec = await getOne("bodies", entryId);
      return rec && typeof rec.html === "string" ? rec.html : null;
    }

    async function putBody(entryId, html) {
      if (!hasIdb || !entryId || typeof html !== "string" || !html) return;
      const bytes = utf8Bytes(html);
      if (bytes > MAX_PERSIST_SINGLE_BODY_BYTES) return;
      await putOne("bodies", { id: entryId, at: Date.now(), bytes, html });
      const all = await getAll("bodies");
      let totalBytes = all.reduce((sum, r) => sum + (Number(r.bytes) || 0), 0);
      if (all.length > MAX_PERSIST_BODIES || totalBytes > MAX_PERSIST_BODY_BYTES) {
        all.sort((a, b) => (a.at || 0) - (b.at || 0));
        let count = all.length;
        for (const stale of all) {
          if (count <= MAX_PERSIST_BODIES && totalBytes <= MAX_PERSIST_BODY_BYTES) break;
          if (stale.id === entryId) continue;
          await delOne("bodies", stale.id);
          count--;
          totalBytes -= Number(stale.bytes) || 0;
        }
      }
    }

    async function clear() {
      if (!hasIdb) return;
      if (backend) {
        backend.streams.clear();
        backend.bodies.clear();
        return;
      }
      await run("streams", "readwrite", (s) => s.clear());
      await run("bodies", "readwrite", (s) => s.clear());
    }

    return { getStream, putStream, getBody, putBody, clear };
  }

  function createController(opts) {
    const recentCache = opts?.recentCache || createRecentCache();
    const state = {
      connected: false,
      host: "https://www.qireader.com.cn",
      user: null,
      bootstrap: null,
      subsById: new Map(),
      subsByFeedId: new Map(),
      activeStreamId: "",
      activeStreamTitle: "",
      activeStreamType: "all", // all | readlater | category | subscription | tag
      activeStreamRawId: "",
      unreadOnly: true,
      order: 0, // 0 newest, 1 oldest
      entries: [],
      end: true,
      loadingStream: false,
      loadingMore: false,
      streamReqSeq: 0,
      streamCache: new Map(),
      selectedEntryId: "",
      rssHtmlById: new Map(),
      fullTextById: new Map(),
      showingFullText: false,
      zen: false,
      prefs: Object.assign({}, DEFAULT_PREFS, PR.ls.get(PREFS_KEY, {})),
    };

    const $ = (sel) => PR.$(sel);
    const navBtnByStream = new Map();
    const folderBadgeById = new Map();
    const subBadgeById = new Map();
    const entryDomById = new Map();
    const inflightEntries = new Map();
    const locallyReadIds = new Set();
    let prefetchStreamId = "";
    let prefetchQueue = [];
    const prefetchQueuedIds = new Set();
    let pumpingPrefetch = false;
    let mobileHistoryPushed = false;
    let ignoreNextPopstate = false;

    function isMobileViewport() {
      return typeof window !== "undefined" && Number(window.innerWidth || 0) > 0 && window.innerWidth <= 780;
    }

    function enterMobileReading() {
      const ws = $("#qrWorkspaceView");
      if (!ws) return;
      const wasReading = ws.classList.contains("qr-mobile-reading");
      ws.classList.add("qr-mobile-reading");
      if (isMobileViewport() && !wasReading && !mobileHistoryPushed && typeof window.history?.pushState === "function") {
        try {
          window.history.pushState({ qrMobileReading: true }, "");
          mobileHistoryPushed = true;
        } catch (_) { /* ignore restricted history contexts */ }
      }
    }

    function exitMobileReading(opts) {
      const ws = $("#qrWorkspaceView");
      if (!ws || !ws.classList.contains("qr-mobile-reading")) {
        if (opts?.fromPopstate) mobileHistoryPushed = false;
        return false;
      }
      ws.classList.remove("qr-mobile-reading");
      if (state.selectedEntryId) {
        patchSelectedEntryDOM(null, state.selectedEntryId, true);
      }
      if (opts?.fromPopstate) {
        mobileHistoryPushed = false;
      } else if (mobileHistoryPushed) {
        mobileHistoryPushed = false;
        if (!opts?.skipHistoryBack && typeof window.history?.back === "function") {
          ignoreNextPopstate = true;
          try {
            window.history.back();
          } catch (_) {
            ignoreNextPopstate = false;
          }
        }
      }
      return true;
    }

    function hasActiveTextSelection() {
      if (typeof window === "undefined" || typeof window.getSelection !== "function") return false;
      try {
        return String(window.getSelection()?.toString() || "").trim().length > 0;
      } catch (_) {
        return false;
      }
    }

    function isHorizontallyScrollableTarget(target, boundary) {
      let node = target || null;
      while (node && node !== boundary) {
        const tag = String(node.tagName || "").toUpperCase();
        if (
          node.id === "qrReaderBar" ||
          node.classList?.contains?.("qr-reader-bar-scroll") ||
          /^(PRE|TABLE|AUDIO|VIDEO|INPUT|TEXTAREA|SELECT|DIALOG)$/.test(tag)
        ) {
          return true;
        }
        const sw = Number(node.scrollWidth || 0);
        const cw = Number(node.clientWidth || 0);
        if (sw > cw + 4) {
          const ox = typeof window !== "undefined" && typeof window.getComputedStyle === "function"
            ? (window.getComputedStyle(node)?.overflowX || "")
            : "";
          if (ox === "auto" || ox === "scroll") return true;
        }
        node = node.parentElement || node.parentNode || null;
      }
      return false;
    }

    function bindMobileSwipeGestures() {
      const readerPane = $("#qrReaderPane");
      if (readerPane) {
        let swipe = null;
        readerPane.addEventListener("touchstart", (e) => {
          const ws = $("#qrWorkspaceView");
          if (!isMobileViewport() || !ws?.classList.contains("qr-mobile-reading")) {
            swipe = null;
            return;
          }
          if (!e.touches || e.touches.length !== 1) {
            swipe = null;
            return;
          }
          if (isHorizontallyScrollableTarget(e.target, readerPane) || hasActiveTextSelection()) {
            swipe = null;
            return;
          }
          const t = e.touches[0];
          swipe = {
            startX: Number(t.clientX || 0),
            startY: Number(t.clientY || 0),
            startAt: Date.now(),
            moved: false,
            lockedHorizontal: false,
            aborted: false,
          };
        }, { passive: true });

        readerPane.addEventListener("touchmove", (e) => {
          if (!swipe || swipe.aborted) return;
          if (!e.touches || e.touches.length !== 1 || hasActiveTextSelection()) {
            swipe.aborted = true;
            return;
          }
          const t = e.touches[0];
          const dx = Number(t.clientX || 0) - swipe.startX;
          const dy = Number(t.clientY || 0) - swipe.startY;
          const elapsed = Date.now() - swipe.startAt;
          if (!swipe.moved && elapsed > 380) {
            swipe.aborted = true;
            return;
          }
          if (Math.abs(dx) > 8 || Math.abs(dy) > 8) swipe.moved = true;
          if (!swipe.lockedHorizontal && (Math.abs(dx) > 12 || Math.abs(dy) > 12)) {
            if (Math.abs(dy) >= Math.abs(dx)) {
              swipe.aborted = true;
              return;
            }
            swipe.lockedHorizontal = true;
          }
        }, { passive: true });

        readerPane.addEventListener("touchend", (e) => {
          const current = swipe;
          swipe = null;
          if (!current || current.aborted) return;
          if (!isMobileViewport() || !$("#qrWorkspaceView")?.classList.contains("qr-mobile-reading")) return;
          const t = e.changedTouches && e.changedTouches[0];
          if (!t || hasActiveTextSelection()) return;
          const dx = Number(t.clientX || 0) - current.startX;
          const dy = Number(t.clientY || 0) - current.startY;
          const dt = Date.now() - current.startAt;
          if (dt <= 650 && Math.abs(dx) >= 56 && Math.abs(dy) <= 48 && Math.abs(dx) >= Math.abs(dy) * 1.6) {
            exitMobileReading();
          }
        }, { passive: true });

        readerPane.addEventListener("touchcancel", () => {
          swipe = null;
        }, { passive: true });
      }

      const feedsPane = $("#qrFeedsPane");
      if (feedsPane) {
        let drawerSwipe = null;
        feedsPane.addEventListener("touchstart", (e) => {
          const ws = $("#qrWorkspaceView");
          if (!ws?.classList.contains("qr-drawer-open") || !e.touches || e.touches.length !== 1) {
            drawerSwipe = null;
            return;
          }
          const t = e.touches[0];
          drawerSwipe = {
            startX: Number(t.clientX || 0),
            startY: Number(t.clientY || 0),
            startAt: Date.now(),
            aborted: false,
          };
        }, { passive: true });

        feedsPane.addEventListener("touchmove", (e) => {
          if (!drawerSwipe || drawerSwipe.aborted) return;
          if (!e.touches || e.touches.length !== 1) {
            drawerSwipe.aborted = true;
            return;
          }
          const t = e.touches[0];
          const dx = Number(t.clientX || 0) - drawerSwipe.startX;
          const dy = Number(t.clientY || 0) - drawerSwipe.startY;
          if (Math.abs(dy) > 12 && Math.abs(dy) >= Math.abs(dx)) {
            drawerSwipe.aborted = true;
          }
        }, { passive: true });

        feedsPane.addEventListener("touchend", (e) => {
          const current = drawerSwipe;
          drawerSwipe = null;
          if (!current || current.aborted) return;
          if (!$("#qrWorkspaceView")?.classList.contains("qr-drawer-open")) return;
          const t = e.changedTouches && e.changedTouches[0];
          if (!t) return;
          const dx = Number(t.clientX || 0) - current.startX;
          const dy = Number(t.clientY || 0) - current.startY;
          const dt = Date.now() - current.startAt;
          if (dt <= 650 && dx <= -50 && Math.abs(dy) <= 44 && Math.abs(dx) >= Math.abs(dy) * 1.6) {
            closeMobileDrawer();
          }
        }, { passive: true });

        feedsPane.addEventListener("touchcancel", () => {
          drawerSwipe = null;
        }, { passive: true });
      }
    }

    function lruSet(map, key, val, limit) {
      if (map.has(key)) map.delete(key);
      map.set(key, val);
      while (map.size > limit) {
        const oldest = map.keys().next().value;
        map.delete(oldest);
      }
    }

    function resetPrefetchQueue(nextStreamId) {
      prefetchStreamId = nextStreamId || "";
      prefetchQueue = [];
      prefetchQueuedIds.clear();
    }

    function applyLocalEntryState(entry, prev) {
      const merged = Object.assign({}, entry);
      if (locallyReadIds.has(merged.id)) merged.unread = false;
      if (prev && prev.savedPaperId && !merged.savedPaperId) {
        merged.savedPaperId = prev.savedPaperId;
      }
      return merged;
    }

    function mergeHeadEntries(existing, incoming, existingEnd, incomingEnd) {
      const prevById = new Map((existing || []).map((e) => [e.id, e]));
      const freshHead = (incoming || []).map((e) => applyLocalEntryState(e, prevById.get(e.id)));
      const headIds = new Set(freshHead.map((e) => e.id));
      // Retain deeper paginated pages when background revalidation only fetches page 1.
      if (Array.isArray(existing) && existing.length > freshHead.length) {
        const tail = [];
        for (const old of existing) {
          if (!headIds.has(old.id)) tail.push(applyLocalEntryState(old, old));
        }
        return {
          entries: freshHead.concat(tail),
          end: Boolean(existingEnd),
        };
      }
      return {
        entries: freshHead,
        end: Boolean(incomingEnd),
      };
    }

    function showAlert(msg) {
      const box = $("#qrAlert");
      if (!box) return;
      if (!msg) {
        box.hidden = true;
        box.textContent = "";
        return;
      }
      box.textContent = msg;
      box.hidden = false;
    }

    function saveLocalPrefs() {
      PR.ls.set(PREFS_KEY, state.prefs);
    }

    function applyTypography() {
      const article = $("#qrArticleView");
      if (article) {
        article.style.setProperty("--qr-fs", state.prefs.fontSize + "px");
        article.style.setProperty("--qr-lh", String(state.prefs.lineHeight));
        article.style.setProperty("--qr-width", state.prefs.width + "px");
        article.style.setProperty("--qr-font", state.prefs.font === "serif" ? "var(--serif-zh)" : "var(--sans-zh)");
      }
      const fs = $("#qrFontSize");
      const fsVal = $("#qrFontSizeVal");
      if (fs) fs.value = String(state.prefs.fontSize);
      if (fsVal) fsVal.textContent = state.prefs.fontSize + "px";

      const lh = $("#qrLineHeight");
      const lhVal = $("#qrLineHeightVal");
      if (lh) lh.value = String(state.prefs.lineHeight);
      if (lhVal) lhVal.textContent = Number(state.prefs.lineHeight).toFixed(2);

      const autoRead = $("#qrAutoRead");
      if (autoRead) autoRead.checked = state.prefs.autoRead !== false;

      PR.$$("#qrWidthSeg button").forEach((b) => b.classList.toggle("active", Number(b.dataset.width) === Number(state.prefs.width)));
      PR.$$("#qrFontSeg button").forEach((b) => b.classList.toggle("active", b.dataset.font === state.prefs.font));
    }

    function showAuthView(message) {
      state.connected = false;
      $("#qrLoadingView").hidden = true;
      $("#qrWorkspaceView").hidden = true;
      $("#qrAuthView").hidden = false;
      $("#qrAccountChip").hidden = true;
      $("#qrNavToggle").hidden = true;
      if ($("#qrListToggleBtn")) $("#qrListToggleBtn").hidden = true;
      const hostSel = $("#qrHostSelect");
      if (hostSel && state.host) hostSel.value = state.host;
      const err = $("#qrAuthError");
      if (err) {
        err.textContent = message || "";
        err.hidden = !message;
      }
    }

    function applyPaneLayout() {
      const ws = $("#qrWorkspaceView");
      if (!ws) return;
      const hideFeeds = Boolean(state.zen || state.prefs.hideFeeds);
      const hideList = Boolean(state.zen || state.prefs.hideList);
      ws.classList.toggle("qr-hide-feeds", hideFeeds);
      ws.classList.toggle("qr-hide-list", hideList);
      ws.classList.toggle("qr-zen", state.zen);

      const navToggle = $("#qrNavToggle");
      if (navToggle) navToggle.setAttribute("aria-pressed", hideFeeds ? "false" : "true");
      const listToggle = $("#qrListToggleBtn");
      if (listToggle) listToggle.setAttribute("aria-pressed", hideList ? "false" : "true");
      const zenBtn = $("#qrZenBtn");
      if (zenBtn) {
        zenBtn.setAttribute("aria-pressed", state.zen ? "true" : "false");
        zenBtn.textContent = state.zen ? PR.t("退出专注") : PR.t("专注阅读");
      }
    }

    function toggleFeedsPane() {
      const ws = $("#qrWorkspaceView");
      if (!ws) return;
      if (window.innerWidth <= 1120) {
        const open = ws.classList.toggle("qr-drawer-open");
        const bd = $("#qrDrawerBackdrop");
        if (bd) bd.hidden = !open;
        return;
      }
      if (state.zen) {
        state.zen = false;
        state.prefs.hideFeeds = false;
      } else {
        state.prefs.hideFeeds = !state.prefs.hideFeeds;
      }
      saveLocalPrefs();
      applyPaneLayout();
    }

    function toggleListPane() {
      if (state.zen) {
        state.zen = false;
        state.prefs.hideList = false;
      } else {
        state.prefs.hideList = !state.prefs.hideList;
      }
      saveLocalPrefs();
      applyPaneLayout();
    }

    function showWorkspaceView() {
      state.connected = true;
      $("#qrLoadingView").hidden = true;
      $("#qrAuthView").hidden = true;
      $("#qrWorkspaceView").hidden = false;
      const navToggle = $("#qrNavToggle");
      if (navToggle) {
        navToggle.hidden = false;
        navToggle.innerHTML = PR.icon("menu");
      }
      const listToggle = $("#qrListToggleBtn");
      if (listToggle) {
        listToggle.hidden = false;
        listToggle.innerHTML = PR.icon("panel");
      }
      const userLabel = state.user?.name || state.user?.email || "QiReader";
      const chip = $("#qrAccountChip");
      if (chip) {
        chip.textContent = userLabel;
        chip.hidden = false;
      }
      const uName = $("#qrUserName");
      const uHost = $("#qrUserHost");
      if (uName) uName.textContent = userLabel;
      if (uHost) uHost.textContent = state.host.replace(/^https?:\/\//, "");
      applyPaneLayout();
    }

    function formatEntryTime(raw) {
      if (!raw) return "";
      let iso = raw;
      const text = String(raw).trim();
      if (/^\d+$/.test(text)) {
        // Ignore 19-digit nanosecond cursor timestamps; convert 10-digit sec or 13-digit ms epochs.
        if (text.length > 14) return "";
        let num = Number(text);
        if (text.length <= 10) num *= 1000;
        iso = new Date(num).toISOString();
      }
      return PR.relTime(iso) || PR.shortTime(iso) || "";
    }

    function subForEntry(entry) {
      if (!entry) return null;
      return (entry.subscriptionId && state.subsById.get(entry.subscriptionId)) ||
        (entry.feedId && state.subsByFeedId.get(entry.feedId)) ||
        null;
    }

    function feedTitleFor(entry) {
      const sub = subForEntry(entry);
      if (sub) return sub.title;
      if (entry.feedTitle) return entry.feedTitle;
      if (entry.url) {
        try { return new URL(entry.url).hostname; } catch (_) { /* ignore */ }
      }
      return "RSS";
    }

    function isReadLater(entry) {
      const rlId = state.bootstrap?.readLaterTagId;
      return Boolean(rlId && Array.isArray(entry.tagIds) && entry.tagIds.includes(rlId));
    }

    function currentEntry() {
      return state.entries.find((e) => e.id === state.selectedEntryId) || null;
    }

    function syncUnreadBadges() {
      if (!state.bootstrap) return;
      let total = 0;
      for (const sub of state.subsById.values()) total += Math.max(0, sub.unreadCount || 0);
      state.bootstrap.totalUnread = total;
      const allCount = $("#qrAllCount");
      if (allCount) {
        allCount.textContent = String(total);
        allCount.hidden = total <= 0;
      }
      for (const folder of state.bootstrap.folders || []) {
        folder.unreadCount = (folder.subscriptions || []).reduce((acc, s) => acc + Math.max(0, s.unreadCount || 0), 0);
      }
    }

    function patchUnreadBadgesDOM() {
      syncUnreadBadges();
      if (!state.bootstrap) return;
      for (const folder of state.bootstrap.folders || []) {
        const badge = folderBadgeById.get(folder.id);
        if (badge) {
          const n = Math.max(0, folder.unreadCount || 0);
          badge.textContent = n > 0 ? String(n) : "";
          badge.hidden = n <= 0;
        }
      }
      for (const [sid, sub] of state.subsById.entries()) {
        const badge = subBadgeById.get(sid);
        if (badge) {
          const n = Math.max(0, sub.unreadCount || 0);
          badge.textContent = n > 0 ? String(n) : "";
          badge.hidden = n <= 0;
        }
      }
    }

    function patchActiveStreamDOM() {
      const allBtn = $("#qrAllBtn");
      const rlBtn = $("#qrReadLaterBtn");
      if (allBtn) allBtn.classList.toggle("active", Boolean(state.activeStreamId && state.activeStreamId === state.bootstrap?.allStreamId));
      if (rlBtn) rlBtn.classList.toggle("active", Boolean(state.activeStreamId && state.activeStreamId === state.bootstrap?.readLaterStreamId));
      for (const [sid, btn] of navBtnByStream.entries()) {
        btn.classList.toggle("active", sid === state.activeStreamId);
      }
    }

    function renderFeedsTree() {
      const tree = $("#qrFeedsTree");
      if (!tree || !state.bootstrap) return;
      syncUnreadBadges();
      navBtnByStream.clear();
      folderBadgeById.clear();
      subBadgeById.clear();
      const filter = ($("#qrFeedFilter")?.value || "").trim().toLowerCase();

      const allBtn = $("#qrAllBtn");
      const rlBtn = $("#qrReadLaterBtn");
      if (allBtn) allBtn.classList.toggle("active", state.activeStreamId && state.activeStreamId === state.bootstrap.allStreamId);
      if (rlBtn) {
        rlBtn.hidden = !state.bootstrap.readLaterStreamId;
        rlBtn.classList.toggle("active", state.activeStreamId && state.activeStreamId === state.bootstrap.readLaterStreamId);
      }

      const frag = document.createDocumentFragment();
      const folders = state.bootstrap.folders || [];
      for (const folder of folders) {
        const subs = (folder.subscriptions || []).filter((s) => !filter || s.title.toLowerCase().includes(filter) || folder.label.toLowerCase().includes(filter));
        if (filter && !subs.length && !folder.label.toLowerCase().includes(filter)) continue;
        const collapsed = !filter && Boolean(state.prefs.collapsedFolders?.[folder.id]);

        const wrap = PR.el("div", { class: "qr-folder" });
        const row = PR.el("div", { class: "qr-folder-row" });
        const toggle = PR.el("button", {
          type: "button",
          class: "qr-folder-toggle",
          text: collapsed ? "▸" : "▾",
          "aria-expanded": collapsed ? "false" : "true",
          title: PR.t("展开或折叠分组"),
          onclick: () => {
            state.prefs.collapsedFolders = state.prefs.collapsedFolders || {};
            state.prefs.collapsedFolders[folder.id] = !collapsed;
            saveLocalPrefs();
            renderFeedsTree();
          },
        });
        const fBtn = PR.el("button", {
          type: "button",
          class: "qr-nav-item" + (state.activeStreamId === folder.streamId ? " active" : ""),
          onclick: () => selectStream(folder.streamId, folder.label, "category", folder.id),
        });
        const fBadge = PR.el("span", { class: "qr-badge", text: folder.unreadCount > 0 ? String(folder.unreadCount) : "" });
        fBadge.hidden = !(folder.unreadCount > 0);
        fBtn.append(PR.el("span", { class: "qr-nav-label", text: folder.label }), fBadge);
        navBtnByStream.set(folder.streamId, fBtn);
        folderBadgeById.set(folder.id, fBadge);
        row.append(toggle, fBtn);
        wrap.append(row);

        if (!collapsed && subs.length) {
          const children = PR.el("div", { class: "qr-folder-children" });
          for (const sub of subs) {
            const sBtn = PR.el("button", {
              type: "button",
              class: "qr-nav-item" + (state.activeStreamId === sub.streamId ? " active" : ""),
              onclick: () => selectStream(sub.streamId, sub.title, "subscription", sub.id),
            });
            const sBadge = PR.el("span", { class: "qr-badge", text: sub.unreadCount > 0 ? String(sub.unreadCount) : "" });
            sBadge.hidden = !(sub.unreadCount > 0);
            sBtn.append(PR.el("span", { class: "qr-nav-label", text: sub.title }), sBadge);
            navBtnByStream.set(sub.streamId, sBtn);
            subBadgeById.set(sub.id, sBadge);
            children.append(sBtn);
          }
          wrap.append(children);
        }
        frag.append(wrap);
      }

      const uncat = (state.bootstrap.uncategorized || []).filter((s) => !filter || s.title.toLowerCase().includes(filter));
      if (uncat.length) {
        frag.append(PR.el("div", { class: "qr-section-label", text: PR.t("订阅源") }));
        for (const sub of uncat) {
          const sBtn = PR.el("button", {
            type: "button",
            class: "qr-nav-item" + (state.activeStreamId === sub.streamId ? " active" : ""),
            onclick: () => selectStream(sub.streamId, sub.title, "subscription", sub.id),
          });
          const sBadge = PR.el("span", { class: "qr-badge", text: sub.unreadCount > 0 ? String(sub.unreadCount) : "" });
          sBadge.hidden = !(sub.unreadCount > 0);
          sBtn.append(PR.el("span", { class: "qr-nav-label", text: sub.title }), sBadge);
          navBtnByStream.set(sub.streamId, sBtn);
          subBadgeById.set(sub.id, sBadge);
          frag.append(sBtn);
        }
      }

      const tags = (state.bootstrap.tags || []).filter((t) => !filter || t.label.toLowerCase().includes(filter));
      if (tags.length) {
        frag.append(PR.el("div", { class: "qr-section-label", text: PR.t("标签") }));
        for (const tag of tags) {
          const tBtn = PR.el("button", {
            type: "button",
            class: "qr-nav-item" + (state.activeStreamId === tag.streamId ? " active" : ""),
            onclick: () => selectStream(tag.streamId, tag.label, "tag", tag.id),
          });
          tBtn.append(PR.el("span", { class: "qr-nav-label", text: "#" + tag.label }));
          navBtnByStream.set(tag.streamId, tBtn);
          frag.append(tBtn);
        }
      }

      if (!frag.childNodes.length) {
        frag.append(PR.el("div", { class: "qr-list-empty", text: filter ? PR.t("没有匹配的订阅源") : PR.t("暂无订阅源，可在 QiReader 官网添加订阅") }));
      }
      tree.innerHTML = "";
      tree.append(frag);
    }

    function filteredEntries() {
      const q = ($("#qrEntryFilter")?.value || "").trim().toLowerCase();
      if (!q) return state.entries;
      return state.entries.filter((e) =>
        (e.title || "").toLowerCase().includes(q) ||
        (e.summary || "").toLowerCase().includes(q) ||
        feedTitleFor(e).toLowerCase().includes(q)
      );
    }

    function populateEntryTop(top, entry) {
      top.innerHTML = "";
      if (entry.unread) top.append(PR.el("span", { class: "qr-unread-dot", "aria-hidden": "true" }));
      top.append(PR.el("span", { class: "qr-entry-feed", text: feedTitleFor(entry) }));
      if (entry.savedPaperId) top.append(PR.el("span", { class: "qr-entry-tag saved", text: PR.t("已入库") }));
      if (isReadLater(entry)) top.append(PR.el("span", { class: "qr-entry-tag later", text: PR.t("稍后读") }));
      const timeStr = formatEntryTime(entry.publishedAt || entry.crawledAt);
      if (timeStr) top.append(PR.el("span", { text: timeStr }));
    }

    function patchEntryCardDOM(entry) {
      if (!entry) return;
      const rec = entryDomById.get(entry.id);
      if (!rec) return;
      const active = entry.id === state.selectedEntryId;
      rec.card.setAttribute("aria-selected", active ? "true" : "false");
      rec.card.classList.toggle("active", active);
      rec.card.classList.toggle("is-read", !entry.unread);
      populateEntryTop(rec.top, entry);
    }

    function patchSelectedEntryDOM(prevId, nextId, shouldScroll) {
      if (prevId && prevId !== nextId) {
        const prev = entryDomById.get(prevId);
        if (prev) {
          prev.card.setAttribute("aria-selected", "false");
          prev.card.classList.remove("active");
        }
      }
      if (nextId) {
        const next = entryDomById.get(nextId);
        if (next) {
          next.card.setAttribute("aria-selected", "true");
          next.card.classList.add("active");
          if (shouldScroll && typeof next.card.scrollIntoView === "function") {
            next.card.scrollIntoView({ block: "nearest" });
          }
        }
      }
    }

    function renderEntryList() {
      const list = $("#qrEntryList");
      if (!list) return;
      const visible = filteredEntries();
      entryDomById.clear();

      const meta = $("#qrStreamMeta");
      if (meta) meta.textContent = PR.t("{n} 篇", { n: visible.length });

      const moreWrap = $("#qrLoadMoreWrap");
      if (moreWrap) moreWrap.hidden = state.end || !state.entries.length;

      if (state.loadingStream && !state.entries.length) {
        list.innerHTML = "";
        list.append(PR.el("div", { class: "qr-list-empty", text: PR.t("正在加载文章列表…") }));
        return;
      }

      if (!visible.length) {
        list.innerHTML = "";
        list.append(PR.el("div", {
          class: "qr-list-empty",
          text: state.unreadOnly ? PR.t("当前没有未读文章") : PR.t("当前订阅流暂无文章"),
        }));
        return;
      }

      const frag = document.createDocumentFragment();
      for (const entry of visible) {
        const card = PR.el("button", {
          type: "button",
          role: "option",
          "aria-selected": entry.id === state.selectedEntryId ? "true" : "false",
          class: "qr-entry-card" + (entry.id === state.selectedEntryId ? " active" : "") + (entry.unread ? "" : " is-read"),
          "data-entry-id": entry.id,
          onclick: () => openEntry(entry.id),
          onpointerenter: () => {
            if (state.activeStreamId && !state.rssHtmlById.has(entry.id) && !inflightEntries.has(entry.id)) {
              void fetchEntriesBatch(state.activeStreamId, [entry]);
            }
          },
        });
        const top = PR.el("div", { class: "qr-entry-top" });
        populateEntryTop(top, entry);
        card.append(top);
        card.append(PR.el("div", { class: "qr-entry-title", text: entry.title }));
        if (entry.summary) card.append(PR.el("div", { class: "qr-entry-summary", text: entry.summary }));
        entryDomById.set(entry.id, { card, top });
        frag.append(card);
      }
      list.innerHTML = "";
      list.append(frag);
    }

    function updateStreamControls() {
      const isTag = state.activeStreamId.startsWith("tag-");
      PR.$$("#qrFilterSeg button").forEach((btn) => {
        const mode = btn.dataset.filter;
        btn.disabled = isTag && mode === "unread";
        btn.classList.toggle("active", (mode === "unread") === (!isTag && state.unreadOnly));
      });
      const orderBtn = $("#qrOrderBtn");
      if (orderBtn) orderBtn.textContent = state.order === 0 ? PR.t("最新优先") : PR.t("最早优先");
      const markAllBtn = $("#qrMarkAllReadBtn");
      if (markAllBtn) markAllBtn.disabled = isTag || !state.entries.length;
    }

    function closeMobileDrawer() {
      $("#qrWorkspaceView")?.classList.remove("qr-drawer-open");
      const bd = $("#qrDrawerBackdrop");
      if (bd) bd.hidden = true;
    }

    function streamCacheKey(streamId, unreadOnly, order) {
      return streamId + "|" + (unreadOnly && !streamId.startsWith("tag-") ? "1" : "0") + "|" + String(order || 0);
    }

    function fetchEntriesBatch(streamId, entriesBatch, persistBodies) {
      if (!streamId || !Array.isArray(entriesBatch) || !entriesBatch.length) return Promise.resolve();
      const missing = [];
      const seen = new Set();
      for (const e of entriesBatch) {
        if (!e || !e.id || seen.has(e.id) || state.rssHtmlById.has(e.id) || inflightEntries.has(e.id)) continue;
        seen.add(e.id);
        missing.push(e);
      }
      if (!missing.length) return Promise.resolve();

      const reqPromise = PR.api("/api/qireader/entries", {
        method: "POST",
        body: {
          stream_id: streamId,
          entries: missing.map((e) => ({ id: e.id, url: e.url || "" })),
        },
      }).then((res) => {
        const contents = res && res.contents && typeof res.contents === "object" ? res.contents : null;
        if (!contents) return;
        let activeUpdated = false;
        for (const [eid, html] of Object.entries(contents)) {
          if (typeof html === "string") {
            lruSet(state.rssHtmlById, eid, html, MAX_RSS_CACHE);
            if (persistBodies) void recentCache.putBody(eid, html);
            if (state.selectedEntryId === eid) activeUpdated = true;
          }
        }
        if (activeUpdated && !state.showingFullText) renderReader();
      }).catch(() => {
        /* individual openEntry still fetches on demand if batch fails */
      }).finally(() => {
        for (const e of missing) {
          if (inflightEntries.get(e.id) === reqPromise) inflightEntries.delete(e.id);
        }
      });

      for (const e of missing) inflightEntries.set(e.id, reqPromise);
      return reqPromise;
    }

    function pumpPrefetchQueue(streamId) {
      if (pumpingPrefetch || !streamId || state.activeStreamId !== streamId) return;
      if (prefetchStreamId !== streamId || !prefetchQueue.length) return;
      pumpingPrefetch = true;
      const chunk = [];
      while (prefetchQueue.length && chunk.length < 20) {
        const entry = prefetchQueue.shift();
        if (!entry || !entry.id) continue;
        prefetchQueuedIds.delete(entry.id);
        if (!state.rssHtmlById.has(entry.id) && !inflightEntries.has(entry.id)) {
          chunk.push(entry);
        }
      }
      if (!chunk.length) {
        pumpingPrefetch = false;
        if (prefetchQueue.length) pumpPrefetchQueue(streamId);
        return;
      }
      void fetchEntriesBatch(streamId, chunk).finally(() => {
        pumpingPrefetch = false;
        if (state.activeStreamId === streamId && prefetchStreamId === streamId && prefetchQueue.length) {
          pumpPrefetchQueue(streamId);
        }
      });
    }

    function prefetchContents(streamId, entries) {
      if (!streamId || !Array.isArray(entries) || !entries.length) return;
      if (prefetchStreamId !== streamId) resetPrefetchQueue(streamId);
      const missing = [];
      const seen = new Set();
      for (const e of entries) {
        if (!e || !e.id || seen.has(e.id) || state.rssHtmlById.has(e.id) || inflightEntries.has(e.id) || prefetchQueuedIds.has(e.id)) continue;
        seen.add(e.id);
        missing.push(e);
      }
      if (!missing.length) return;
      // Fetch first 8 entries immediately (~25 KB) for instant clicks, then drain ALL
      // remaining loaded entries sequentially in 20-item chunks so no loaded article is skipped.
      const urgent = missing.slice(0, 8);
      const rest = missing.slice(8);
      for (const e of rest) {
        prefetchQueue.push(e);
        prefetchQueuedIds.add(e.id);
      }
      const firstPromise = fetchEntriesBatch(streamId, urgent, true);
      if (rest.length) {
        void firstPromise.finally(() => pumpPrefetchQueue(streamId));
      }
    }

    function applyUnreadCounts(countsMap) {
      if (!countsMap || typeof countsMap !== "object") return;
      for (const sub of state.subsById.values()) {
        sub.unreadCount = Math.max(0, Number(countsMap[sub.id] || 0));
      }
      if (subBadgeById.size > 0 || folderBadgeById.size > 0) patchUnreadBadgesDOM();
      else renderFeedsTree();
    }

    async function selectStream(streamId, title, type, rawId, preloaded) {
      if (!streamId) return;
      closeMobileDrawer();
      state.activeStreamId = streamId;
      state.activeStreamTitle = title || PR.t("全部文章");
      state.activeStreamType = type || "all";
      state.activeStreamRawId = rawId || "";
      state.selectedEntryId = "";
      state.showingFullText = false;
      if (streamId.startsWith("tag-")) state.unreadOnly = false;
      $("#qrStreamTitle").textContent = state.activeStreamTitle;
      exitMobileReading();
      if (navBtnByStream.size > 0) patchActiveStreamDOM();
      else renderFeedsTree();
      renderReader();
      updateStreamControls();

      const cacheKey = streamCacheKey(streamId, state.unreadOnly, state.order);
      if (preloaded && preloaded.id === streamId && Array.isArray(preloaded.entries)) {
        state.entries = preloaded.entries.slice();
        state.end = Boolean(preloaded.end);
        lruSet(state.streamCache, cacheKey, {
          entries: state.entries.slice(),
          end: state.end,
        }, MAX_STREAM_CACHE);
        void recentCache.putStream(cacheKey, state.entries, state.end);
        updateStreamControls();
        renderEntryList();
        prefetchContents(streamId, state.entries);
        return;
      }

      let cached = state.streamCache.get(cacheKey);
      if (!cached) {
        cached = await recentCache.getStream(cacheKey);
        if (cached && state.activeStreamId === streamId) {
          lruSet(state.streamCache, cacheKey, {
            entries: cached.entries.slice(),
            end: cached.end,
          }, MAX_STREAM_CACHE);
        }
      }
      if (state.activeStreamId !== streamId) return;
      if (cached) {
        state.entries = cached.entries.slice();
        state.end = cached.end;
        updateStreamControls();
        renderEntryList();
        prefetchContents(streamId, state.entries);
        await loadStream(false, { silent: true });
      } else {
        state.entries = [];
        state.end = true;
        await loadStream(false);
      }
    }

    async function loadStream(append, opts) {
      const options = opts || {};
      if (!state.activeStreamId) return;
      if (append && state.loadingMore) return;
      const reqId = ++state.streamReqSeq;
      const targetStreamId = state.activeStreamId;
      const targetUnread = state.unreadOnly && !targetStreamId.startsWith("tag-");
      const targetOrder = state.order;
      const isSilent = Boolean(options.silent && !append);
      if (append) state.loadingMore = true;
      else if (!isSilent) state.loadingStream = true;
      showAlert("");
      if (!append && !isSilent) renderEntryList();
      const loadMoreBtn = $("#qrLoadMoreBtn");
      if (loadMoreBtn && append) loadMoreBtn.disabled = true;

      try {
        const params = new URLSearchParams({
          streamId: targetStreamId,
          unreadOnly: targetUnread ? "1" : "0",
          order: String(targetOrder),
          count: "30",
        });
        if (append && state.entries.length) {
          const last = state.entries[state.entries.length - 1];
          if (last.timestamp) params.set(targetOrder === 0 ? "olderThan" : "newerThan", last.timestamp);
        }
        const streamPromise = PR.api("/api/qireader/stream?" + params.toString());
        const countsPromise = options.refreshCounts ? PR.api("/api/qireader/counts").catch(() => null) : Promise.resolve(null);
        const [data, countsData] = await Promise.all([streamPromise, countsPromise]);
        if (reqId !== state.streamReqSeq || targetStreamId !== state.activeStreamId) return;
        const incoming = Array.isArray(data.entries) ? data.entries : [];
        if (append) {
          const seen = new Set(state.entries.map((e) => e.id));
          for (const item of incoming) {
            if (!seen.has(item.id)) state.entries.push(applyLocalEntryState(item, null));
          }
          state.end = Boolean(data.end);
        } else if (isSilent && state.entries.length) {
          const merged = mergeHeadEntries(state.entries, incoming, state.end, data.end);
          state.entries = merged.entries;
          state.end = merged.end;
        } else {
          state.entries = incoming.map((item) => applyLocalEntryState(item, null));
          state.end = Boolean(data.end);
        }
        const cacheKey = streamCacheKey(targetStreamId, targetUnread, targetOrder);
        lruSet(state.streamCache, cacheKey, {
          entries: state.entries.slice(),
          end: state.end,
        }, MAX_STREAM_CACHE);
        void recentCache.putStream(cacheKey, state.entries, state.end);
        if (countsData && countsData.unreadCounts) applyUnreadCounts(countsData.unreadCounts);
        prefetchContents(targetStreamId, incoming);
      } catch (err) {
        if (reqId !== state.streamReqSeq) return;
        if (handleAuthError(err)) return;
        if (isSilent && state.entries.length) {
          showAlert(PR.t("当前处于离线模式，正在显示本机缓存的最近列表"));
        } else {
          showAlert(err.message);
        }
      } finally {
        if (append) {
          state.loadingMore = false;
          if (loadMoreBtn) loadMoreBtn.disabled = false;
        }
        if (reqId === state.streamReqSeq) {
          state.loadingStream = false;
          updateStreamControls();
          renderEntryList();
        }
      }
    }

    function updateReaderActionButtons(entry) {
      const readBtn = $("#qrReadToggleBtn");
      if (readBtn) readBtn.textContent = entry.unread ? PR.t("标为已读") : PR.t("标为未读");

      const rlBtn = $("#qrReadLaterToggleBtn");
      if (rlBtn) {
        const active = isReadLater(entry);
        rlBtn.hidden = !state.bootstrap?.readLaterTagId;
        rlBtn.textContent = active ? PR.t("移出稍后读") : PR.t("稍后读");
        rlBtn.classList.toggle("line", active);
      }

      const ftBtn = $("#qrFullTextBtn");
      if (ftBtn) {
        ftBtn.hidden = !entry.url;
        ftBtn.textContent = state.showingFullText ? PR.t("返回 RSS 原文") : PR.t("抓取全文");
        ftBtn.classList.toggle("line", state.showingFullText);
      }

      const hasSaved = Boolean(entry.savedPaperId);
      const savedUrl = hasSaved ? "/read/" + encodeURIComponent(entry.savedPaperId) : "#";
      const openLink = $("#qrOpenSavedLink");
      if (openLink) {
        openLink.hidden = !hasSaved;
        openLink.href = savedUrl;
      }
      const savedPill = $("#qrArticleSavedPill");
      if (savedPill) savedPill.hidden = !hasSaved;

      const saveBtn = $("#qrSaveBtn");
      if (saveBtn) saveBtn.textContent = hasSaved ? PR.t("已在文献库") : PR.t("保存到文献库");

      const ftPill = $("#qrArticleFullTextPill");
      if (ftPill) ftPill.hidden = !state.showingFullText;

      const origLink = $("#qrOriginalLink");
      if (origLink) {
        origLink.hidden = !entry.url;
        origLink.href = entry.url || "#";
      }
    }

    function renderReader() {
      const entry = currentEntry();
      const bar = $("#qrReaderBar");
      const empty = $("#qrReaderEmpty");
      const view = $("#qrArticleView");
      if (!entry) {
        if (bar) bar.hidden = true;
        if (empty) empty.hidden = false;
        if (view) view.hidden = true;
        return;
      }
      if (bar) bar.hidden = false;
      if (empty) empty.hidden = true;
      if (view) view.hidden = false;

      $("#qrArticleFeed").textContent = feedTitleFor(entry);
      const authorEl = $("#qrArticleAuthor");
      if (authorEl) {
        authorEl.textContent = entry.author || "";
        authorEl.hidden = !entry.author;
      }
      const timeEl = $("#qrArticleTime");
      if (timeEl) timeEl.textContent = formatEntryTime(entry.publishedAt || entry.crawledAt);
      $("#qrArticleTitle").textContent = entry.title || "";

      const attWrap = $("#qrArticleAttachments");
      if (attWrap) {
        const media = (entry.attachments || []).filter((a) => /^(audio|video)\//i.test(a.mimeType || ""));
        attWrap.innerHTML = "";
        attWrap.hidden = !media.length;
        for (const m of media) {
          const tag = m.mimeType.toLowerCase().startsWith("video/") ? "video" : "audio";
          attWrap.append(PR.el(tag, { controls: true, preload: "metadata", src: m.url }));
        }
      }

      const body = $("#qrArticleBody");
      if (body) {
        const html = state.showingFullText
          ? state.fullTextById.get(entry.id)
          : state.rssHtmlById.get(entry.id);
        if (html == null) {
          body.innerHTML = "";
          body.append(PR.el("p", { class: "qr-list-empty", text: PR.t("正在加载正文…") }));
        } else if (html.trim()) {
          body.innerHTML = html;
        } else if (entry.summary) {
          body.innerHTML = "";
          body.append(PR.el("p", { text: entry.summary }));
        } else {
          body.innerHTML = "";
          body.append(PR.el("p", { class: "qr-list-empty", text: PR.t("该条目仅包含标题或摘要，可点击「抓取全文」加载原网页正文。") }));
        }
      }

      updateReaderActionButtons(entry);
      applyTypography();
    }

    async function openEntry(entryId, opts) {
      const idx = state.entries.findIndex((e) => e.id === entryId);
      const entry = idx >= 0 ? state.entries[idx] : null;
      if (!entry) return;
      const prevId = state.selectedEntryId;
      state.selectedEntryId = entryId;
      state.showingFullText = false;
      enterMobileReading();
      if (entryDomById.has(entryId)) patchSelectedEntryDOM(prevId, entryId, Boolean(opts?.scrollIntoView));
      else renderEntryList();
      renderReader();
      const scroll = $("#qrReaderScroll");
      if (scroll) scroll.scrollTop = 0;

      if (entry.unread && state.prefs.autoRead !== false) {
        void toggleEntryRead(entry, false, true);
      }

      // Lookahead prefetch for the next 3 entries so J/K stepping feels instantaneous.
      const ahead = state.entries.slice(idx + 1, idx + 4);
      if (ahead.length) void fetchEntriesBatch(state.activeStreamId, ahead);

      if (!state.rssHtmlById.has(entryId)) {
        const persistedHtml = await recentCache.getBody(entryId);
        if (typeof persistedHtml === "string") {
          lruSet(state.rssHtmlById, entryId, persistedHtml, MAX_RSS_CACHE);
          if (state.selectedEntryId === entryId && !state.showingFullText) renderReader();
        }
      }
      if (!state.rssHtmlById.has(entryId)) {
        const pending = inflightEntries.get(entryId);
        if (pending) await pending;
      }
      if (!state.rssHtmlById.has(entryId)) {
        try {
          const qs = new URLSearchParams({
            streamId: state.activeStreamId,
            entryId: entry.id,
            url: entry.url || "",
          });
          const data = await PR.api("/api/qireader/entry?" + qs.toString());
          const html = data.html || "";
          lruSet(state.rssHtmlById, entryId, html, MAX_RSS_CACHE);
          if (html) void recentCache.putBody(entryId, html);
          if (data.savedPaperId) entry.savedPaperId = data.savedPaperId;
          if (state.selectedEntryId === entryId) {
            renderReader();
            patchEntryCardDOM(entry);
          }
        } catch (err) {
          if (handleAuthError(err)) return;
          if (state.selectedEntryId === entryId) {
            lruSet(state.rssHtmlById, entryId, "", MAX_RSS_CACHE);
            renderReader();
            PR.toast(err.message);
          }
        }
      } else {
        const html = state.rssHtmlById.get(entryId);
        if (html) void recentCache.putBody(entryId, html);
      }
    }

    function adjustSubUnread(entry, delta) {
      const sub = subForEntry(entry);
      if (!sub) return;
      sub.unreadCount = Math.max(0, (sub.unreadCount || 0) + delta);
      if (subBadgeById.size > 0 || folderBadgeById.size > 0) patchUnreadBadgesDOM();
      else renderFeedsTree();
    }

    async function toggleEntryRead(entry, makeUnread, silent) {
      if (!entry) return;
      const prev = entry.unread;
      if (prev === makeUnread) return;
      entry.unread = makeUnread;
      if (makeUnread) locallyReadIds.delete(entry.id);
      else locallyReadIds.add(entry.id);
      adjustSubUnread(entry, makeUnread ? 1 : -1);
      patchEntryCardDOM(entry);
      if (state.selectedEntryId === entry.id) updateReaderActionButtons(entry);
      try {
        if (makeUnread) {
          await PR.api("/api/qireader/mark-unread", { method: "POST", body: { entry_id: entry.id } });
        } else {
          await PR.api("/api/qireader/mark-read", { method: "POST", body: { type: "entries", entry_ids: [entry.id] } });
        }
        if (!silent) PR.toast(makeUnread ? PR.t("已标为未读") : PR.t("已标为已读"));
      } catch (err) {
        entry.unread = prev;
        if (prev) locallyReadIds.delete(entry.id);
        else locallyReadIds.add(entry.id);
        adjustSubUnread(entry, prev ? 1 : -1);
        patchEntryCardDOM(entry);
        if (state.selectedEntryId === entry.id) updateReaderActionButtons(entry);
        if (!handleAuthError(err) && !silent) PR.toast(err.message);
      }
    }

    async function toggleReadLater(entry) {
      const tagId = state.bootstrap?.readLaterTagId;
      if (!entry || !tagId) return;
      const nextActive = !isReadLater(entry);
      const prevTags = Array.isArray(entry.tagIds) ? entry.tagIds.slice() : [];
      entry.tagIds = nextActive ? Array.from(new Set(prevTags.concat(tagId))) : prevTags.filter((x) => x !== tagId);
      patchEntryCardDOM(entry);
      if (state.selectedEntryId === entry.id) updateReaderActionButtons(entry);
      try {
        await PR.api("/api/qireader/tag", {
          method: "POST",
          body: {
            entry_id: entry.id,
            tag_id: tagId,
            active: nextActive,
            entry_type: entry.isSaved || state.activeStreamId.startsWith("tag-") ? "saved" : "feed",
          },
        });
        PR.toast(nextActive ? PR.t("已加入稍后读") : PR.t("已移出稍后读"));
      } catch (err) {
        entry.tagIds = prevTags;
        patchEntryCardDOM(entry);
        if (state.selectedEntryId === entry.id) updateReaderActionButtons(entry);
        if (!handleAuthError(err)) PR.toast(err.message);
      }
    }

    async function toggleFullText() {
      const entry = currentEntry();
      if (!entry || !entry.url) return;
      if (state.showingFullText) {
        state.showingFullText = false;
        renderReader();
        return;
      }
      if (state.fullTextById.has(entry.id)) {
        state.showingFullText = true;
        renderReader();
        return;
      }
      const btn = $("#qrFullTextBtn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = PR.t("正在抓取全文…");
      }
      try {
        const res = await PR.api("/api/qireader/fulltext", { method: "POST", body: { url: entry.url } });
        lruSet(state.fullTextById, entry.id, res.html || "", MAX_FULLTEXT_CACHE);
        state.showingFullText = true;
        renderReader();
        PR.toast(PR.t("已切换为全文模式"));
      } catch (err) {
        PR.toast(err.message);
      } finally {
        if (btn) btn.disabled = false;
        if (currentEntry()?.id === entry.id) updateReaderActionButtons(entry);
      }
    }

    async function saveCurrentEntry(translate) {
      const entry = currentEntry();
      if (!entry) return;
      const saveBtn = $("#qrSaveBtn");
      const trBtn = $("#qrSaveTranslateBtn");
      if (saveBtn) saveBtn.disabled = true;
      if (trBtn) trBtn.disabled = true;
      try {
        const html = state.showingFullText
          ? (state.fullTextById.get(entry.id) || state.rssHtmlById.get(entry.id) || "")
          : (state.rssHtmlById.get(entry.id) || "");
        const res = await PR.api("/api/qireader/save", {
          method: "POST",
          body: {
            stream_id: state.activeStreamId,
            html,
            translate: Boolean(translate),
            mode: "rss",
            entry: {
              id: entry.id,
              title: entry.title,
              url: entry.url,
              author: entry.author,
              summary: entry.summary,
              publishedAt: entry.publishedAt || entry.crawledAt || "",
              feedTitle: feedTitleFor(entry),
            },
          },
        });
        entry.savedPaperId = res.id;
        patchEntryCardDOM(entry);
        updateReaderActionButtons(entry);
        const readerUrl = res.reader_url || "/read/" + encodeURIComponent(res.id);
        PR.toast(
          translate ? PR.t("已保存到文献库并加入翻译队列") : PR.t("已保存到文献库"),
          { label: PR.t("打开阅读器"), fn: () => PR.navigateWorkspace(readerUrl) },
          6000
        );
      } catch (err) {
        PR.toast(err.message);
      } finally {
        if (saveBtn) saveBtn.disabled = false;
        if (trBtn) trBtn.disabled = false;
      }
    }

    async function markStreamAllRead() {
      if (!state.activeStreamId || state.activeStreamId.startsWith("tag-") || !state.entries.length) return;
      const ok = PR.confirm
        ? await PR.confirm({
            title: PR.t("确认全部标为已读"),
            message: PR.t("将「{name}」中的未读文章全部标为已读？", { name: state.activeStreamTitle }),
            okLabel: PR.t("全部标为已读"),
          })
        : true;
      if (!ok) return;

      // Preserve full 19-digit cursor string precision via BigInt rather than IEEE-754 Number.
      let newestTs = "";
      for (const e of state.entries) {
        const ts = String(e.timestamp || "").trim();
        if (!ts) continue;
        if (!newestTs) {
          newestTs = ts;
        } else if (/^\d+$/.test(ts) && /^\d+$/.test(newestTs)) {
          if (BigInt(ts) > BigInt(newestTs)) newestTs = ts;
        } else if (ts > newestTs) {
          newestTs = ts;
        }
      }
      const body = state.activeStreamType === "subscription"
        ? { type: "subscription", subscription_id: state.activeStreamRawId, as_of: newestTs }
        : { type: "category", category_id: state.activeStreamRawId || state.bootstrap?.allCategoryId || "", as_of: newestTs };

      try {
        await PR.api("/api/qireader/mark-read", { method: "POST", body });
        for (const e of state.entries) e.unread = false;
        if (state.activeStreamType === "subscription") {
          const sub = state.subsById.get(state.activeStreamRawId);
          if (sub) sub.unreadCount = 0;
        } else if (state.activeStreamType === "category") {
          const folder = (state.bootstrap?.folders || []).find((f) => f.id === state.activeStreamRawId);
          if (folder) {
            for (const sub of folder.subscriptions || []) sub.unreadCount = 0;
          }
        } else {
          for (const sub of state.subsById.values()) sub.unreadCount = 0;
        }
        if (subBadgeById.size > 0 || folderBadgeById.size > 0) patchUnreadBadgesDOM();
        else renderFeedsTree();
        for (const e of state.entries) patchEntryCardDOM(e);
        if (currentEntry()) updateReaderActionButtons(currentEntry());
        PR.toast(PR.t("已全部标为已读"));
      } catch (err) {
        if (!handleAuthError(err)) PR.toast(err.message);
      }
    }

    function stepEntry(delta) {
      const visible = filteredEntries();
      if (!visible.length) return;
      const idx = visible.findIndex((e) => e.id === state.selectedEntryId);
      const nextIdx = idx < 0 ? 0 : Math.max(0, Math.min(visible.length - 1, idx + delta));
      if (visible[nextIdx]) void openEntry(visible[nextIdx].id, { scrollIntoView: true });
    }

    function toggleZen() {
      state.zen = !state.zen;
      applyPaneLayout();
    }

    function clearBootstrapSnapshot() {
      try { PR.ls.set(SNAP_KEY, null); } catch (_) { /* ignore */ }
      void recentCache.clear();
    }

    function saveBootstrapSnapshot(data) {
      if (!data || !data.connected) return;
      try {
        const initStream = data.initialStream && Array.isArray(data.initialStream.entries)
          ? {
              id: data.initialStream.id,
              end: Boolean(data.initialStream.end) && data.initialStream.entries.length <= 20,
              entries: data.initialStream.entries.slice(0, 20).map((e) => ({
                id: e.id,
                title: e.title || "",
                summary: String(e.summary || "").slice(0, 180),
                url: e.url || "",
                author: e.author || "",
                publishedAt: e.publishedAt || "",
                crawledAt: e.crawledAt || "",
                timestamp: e.timestamp || "",
                unread: Boolean(e.unread),
                tagIds: Array.isArray(e.tagIds) ? e.tagIds.slice(0, 8) : [],
                isSaved: Boolean(e.isSaved),
                subscriptionId: e.subscriptionId || "",
                feedId: e.feedId || "",
                feedTitle: e.feedTitle || "",
                savedPaperId: e.savedPaperId || "",
                attachments: [],
              })),
            }
          : null;
        PR.ls.set(SNAP_KEY, {
          connected: true,
          host: data.host || state.host,
          user: data.user || null,
          allCategoryId: data.allCategoryId || "",
          allStreamId: data.allStreamId || "",
          readLaterTagId: data.readLaterTagId || "",
          readLaterStreamId: data.readLaterStreamId || "",
          totalUnread: Number(data.totalUnread || 0),
          folders: (data.folders || []).map((f) => ({
            id: f.id,
            label: f.label,
            streamId: f.streamId,
            unreadCount: Number(f.unreadCount || 0),
            subscriptions: (f.subscriptions || []).map((s) => ({ id: s.id })),
          })),
          uncategorized: (data.uncategorized || []).map((s) => ({ id: s.id })),
          subscriptions: (data.subscriptions || []).map((s) => ({
            id: s.id,
            feedId: s.feedId || "",
            title: s.title || "",
            streamId: s.streamId || "",
            unreadCount: Number(s.unreadCount || 0),
          })),
          tags: (data.tags || []).map((t) => ({ id: t.id, label: t.label, streamId: t.streamId })),
          initialStream: initStream,
        });
      } catch (_) { /* ignore storage quota errors */ }
    }

    function applyBootstrapData(data) {
      if (data.token) PR.token = data.token;
      if (data.host) state.host = data.host;
      state.user = data.user || null;
      state.bootstrap = data;
      state.subsById.clear();
      state.subsByFeedId.clear();
      // Canonicalize subscription object references across folders, uncategorized and lookup maps
      // so unread badge decrements reflect immediately everywhere in the sidebar.
      for (const sub of data.subscriptions || []) {
        state.subsById.set(sub.id, sub);
        if (sub.feedId) state.subsByFeedId.set(sub.feedId, sub);
      }
      for (const folder of data.folders || []) {
        folder.subscriptions = (folder.subscriptions || []).map((s) => state.subsById.get(s.id) || s);
      }
      data.uncategorized = (data.uncategorized || []).map((s) => state.subsById.get(s.id) || s);
    }

    function defaultStreamMeta(data) {
      const streamId = data.allStreamId || data.subscriptions?.[0]?.streamId || data.readLaterStreamId || "";
      const title = data.allStreamId ? PR.t("全部文章") : (data.subscriptions?.[0]?.title || PR.t("稍后读"));
      const type = data.allStreamId ? "all" : (data.subscriptions?.[0] ? "subscription" : "readlater");
      const rawId = data.allStreamId ? data.allCategoryId : (data.subscriptions?.[0]?.id || data.readLaterTagId || "");
      return { streamId, title, type, rawId };
    }

    function hydrateFromSnapshot() {
      const snap = PR.ls.get(SNAP_KEY, null);
      if (!snap || !snap.connected || !Array.isArray(snap.subscriptions)) return false;
      applyBootstrapData(snap);
      showWorkspaceView();
      const def = defaultStreamMeta(snap);
      if (def.streamId) {
        state.activeStreamId = def.streamId;
        state.activeStreamTitle = def.title;
        state.activeStreamType = def.type;
        state.activeStreamRawId = def.rawId;
        if (def.streamId.startsWith("tag-")) state.unreadOnly = false;
        const titleEl = $("#qrStreamTitle");
        if (titleEl) titleEl.textContent = def.title;
      }
      renderFeedsTree();
      if (snap.initialStream && snap.initialStream.id === def.streamId && Array.isArray(snap.initialStream.entries)) {
        state.entries = snap.initialStream.entries.slice();
        state.end = Boolean(snap.initialStream.end);
      }
      updateStreamControls();
      renderEntryList();
      renderReader();
      return true;
    }

    function handleAuthError(err) {
      const msg = err?.message || "";
      if (msg.includes("登录已失效") || msg.includes("expired") || msg.includes("401")) { // i18n-ok: auth fallback match
        clearBootstrapSnapshot();
        showAuthView(msg);
        return true;
      }
      return false;
    }

    async function loadBootstrap(includeStream, opts) {
      const options = opts || {};
      showAlert("");
      const bootSeq = state.streamReqSeq;
      const bootUnread = state.unreadOnly;
      const bootOrder = state.order;
      const params = new URLSearchParams();
      if (includeStream) {
        params.set("includeStream", "1");
        params.set("unreadOnly", state.unreadOnly ? "1" : "0");
        params.set("order", String(state.order));
      }
      if (options.forceRefresh) params.set("refresh", "1");
      const qs = params.toString() ? "?" + params.toString() : "";
      const data = await PR.api("/api/qireader/bootstrap" + qs);
      if (data.token) PR.token = data.token;
      if (data.host) state.host = data.host;
      if (!data.connected) {
        clearBootstrapSnapshot();
        showAuthView("");
        return false;
      }
      applyBootstrapData(data);
      saveBootstrapSnapshot(data);
      showWorkspaceView();
      renderFeedsTree();

      const def = defaultStreamMeta(data);
      if (options.silent && state.activeStreamId) {
        if (data.initialStream && data.initialStream.id === def.streamId && Array.isArray(data.initialStream.entries)) {
          const cacheKey = streamCacheKey(def.streamId, bootUnread, bootOrder);
          const existingCache = state.streamCache.get(cacheKey);
          const mergedCache = mergeHeadEntries(
            existingCache ? existingCache.entries : [],
            data.initialStream.entries,
            existingCache ? existingCache.end : data.initialStream.end,
            data.initialStream.end
          );
          lruSet(state.streamCache, cacheKey, mergedCache, MAX_STREAM_CACHE);
          if (state.activeStreamId === def.streamId && state.streamReqSeq === bootSeq && state.unreadOnly === bootUnread && state.order === bootOrder) {
            const openId = state.selectedEntryId;
            const openEntryObj = openId ? currentEntry() : null;
            const merged = mergeHeadEntries(state.entries, data.initialStream.entries, state.end, data.initialStream.end);
            if (openEntryObj && !merged.entries.some((e) => e.id === openId)) merged.entries.unshift(openEntryObj);
            state.entries = merged.entries;
            state.end = merged.end;
            updateStreamControls();
            renderEntryList();
            prefetchContents(def.streamId, state.entries);
          }
        }
        return true;
      }

      if (def.streamId) {
        await selectStream(def.streamId, def.title, def.type, def.rawId, data.initialStream || null);
      } else {
        renderEntryList();
        renderReader();
      }
      return true;
    }

    async function runLogin(body, triggerBtn) {
      const errBox = $("#qrAuthError");
      if (errBox) {
        errBox.hidden = true;
        errBox.textContent = "";
      }
      if (triggerBtn) triggerBtn.disabled = true;
      try {
        const res = await PR.api("/api/qireader/login", { method: "POST", body });
        if (res.token) PR.token = res.token;
        state.host = res.host || body.host || state.host;
        if ($("#qrPasswordInput")) $("#qrPasswordInput").value = "";
        if ($("#qrCookieInput")) $("#qrCookieInput").value = "";
        await loadBootstrap(true);
        PR.toast(PR.t("已连接 QiReader"));
      } catch (err) {
        if (errBox) {
          errBox.textContent = err.message;
          errBox.hidden = false;
        }
      } finally {
        if (triggerBtn) triggerBtn.disabled = false;
      }
    }

    async function submitLogin(e) {
      if (e) e.preventDefault();
      const host = $("#qrHostSelect")?.value || state.host;
      await runLogin({
        mode: "password",
        host,
        email: ($("#qrEmailInput")?.value || "").trim(),
        password: $("#qrPasswordInput")?.value || "",
      }, $("#qrLoginSubmit"));
    }

    async function submitCookieLogin() {
      const host = $("#qrHostSelect")?.value || state.host;
      await runLogin({
        mode: "cookie",
        host,
        cookie: ($("#qrCookieInput")?.value || "").trim(),
      }, $("#qrCookieLoginBtn"));
    }

    async function doLogout() {
      const ok = PR.confirm
        ? await PR.confirm({
            title: PR.t("退出 QiReader 登录"),
            message: PR.t("将清除 EasyRead 服务器保存的 QiReader 会话 Cookie，已保存到文献库的文章不受影响。"),
            okLabel: PR.t("退出登录"),
          })
        : true;
      if (!ok) return;
      try {
        await PR.api("/api/qireader/logout", { method: "POST", body: {} });
      } catch (_) { /* ignore */ }
      resetPrefetchQueue("");
      clearBootstrapSnapshot();
      locallyReadIds.clear();
      state.bootstrap = null;
      state.entries = [];
      state.streamCache.clear();
      state.selectedEntryId = "";
      state.rssHtmlById.clear();
      state.fullTextById.clear();
      inflightEntries.clear();
      showAuthView("");
      PR.toast(PR.t("已退出 QiReader"));
    }

    function bindEvents() {
      $("#qrLoginForm")?.addEventListener("submit", submitLogin);
      $("#qrCookieLoginBtn")?.addEventListener("click", () => void submitCookieLogin());

      $("#qrAllBtn")?.addEventListener("click", () => {
        if (state.bootstrap?.allStreamId) {
          void selectStream(state.bootstrap.allStreamId, PR.t("全部文章"), "all", state.bootstrap.allCategoryId);
        }
      });
      $("#qrReadLaterBtn")?.addEventListener("click", () => {
        if (state.bootstrap?.readLaterStreamId) {
          void selectStream(state.bootstrap.readLaterStreamId, PR.t("稍后读"), "readlater", state.bootstrap.readLaterTagId);
        }
      });
      $("#qrFeedFilter")?.addEventListener("input", () => renderFeedsTree());
      $("#qrEntryFilter")?.addEventListener("input", () => renderEntryList());

      PR.$$("#qrFilterSeg button").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (btn.disabled) return;
          const nextUnread = btn.dataset.filter === "unread";
          if (state.unreadOnly === nextUnread) return;
          state.unreadOnly = nextUnread;
          updateStreamControls();
          void loadStream(false);
        });
      });

      $("#qrOrderBtn")?.addEventListener("click", () => {
        state.order = state.order === 0 ? 1 : 0;
        updateStreamControls();
        void loadStream(false);
      });
      $("#qrRefreshStreamBtn")?.addEventListener("click", () => void loadStream(false, { refreshCounts: true }));
      $("#qrRefreshFeedsBtn")?.addEventListener("click", () => void loadBootstrap(true, { forceRefresh: true }));
      $("#qrMarkAllReadBtn")?.addEventListener("click", () => void markStreamAllRead());
      $("#qrLoadMoreBtn")?.addEventListener("click", () => void loadStream(true));
      $("#qrEntryList")?.addEventListener("scroll", () => {
        const list = $("#qrEntryList");
        if (!list || state.end || state.loadingMore || ($("#qrEntryFilter")?.value || "").trim()) return;
        if (list.scrollHeight - list.scrollTop - list.clientHeight < 240) {
          void loadStream(true);
        }
      });
      $("#qrLogoutBtn")?.addEventListener("click", () => void doLogout());

      $("#qrMobileBackBtn")?.addEventListener("click", () => {
        exitMobileReading();
      });
      bindMobileSwipeGestures();
      window.addEventListener?.("popstate", () => {
        if (ignoreNextPopstate) {
          ignoreNextPopstate = false;
          return;
        }
        if ($("#qrWorkspaceView")?.classList.contains("qr-mobile-reading")) {
          exitMobileReading({ fromPopstate: true });
        }
      });
      $("#qrZenBtn")?.addEventListener("click", toggleZen);
      $("#qrPrevBtn")?.addEventListener("click", () => stepEntry(-1));
      $("#qrNextBtn")?.addEventListener("click", () => stepEntry(1));
      $("#qrReadToggleBtn")?.addEventListener("click", () => {
        const entry = currentEntry();
        if (entry) void toggleEntryRead(entry, !entry.unread, false);
      });
      $("#qrReadLaterToggleBtn")?.addEventListener("click", () => {
        const entry = currentEntry();
        if (entry) void toggleReadLater(entry);
      });
      $("#qrFullTextBtn")?.addEventListener("click", () => void toggleFullText());
      $("#qrSaveBtn")?.addEventListener("click", () => void saveCurrentEntry(false));
      $("#qrSaveTranslateBtn")?.addEventListener("click", () => void saveCurrentEntry(true));

      $("#qrNavToggle")?.addEventListener("click", toggleFeedsPane);
      $("#qrListToggleBtn")?.addEventListener("click", toggleListPane);
      $("#qrDrawerBackdrop")?.addEventListener("click", closeMobileDrawer);

      // 排版浮层
      const typeBtn = $("#qrTypeBtn");
      const typePop = $("#qrTypePopover");
      typeBtn?.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!typePop) return;
        const open = typePop.hidden;
        typePop.hidden = !open;
        typeBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      document.addEventListener("click", (e) => {
        if (typePop && !typePop.hidden && !typePop.contains(e.target) && e.target !== typeBtn) {
          typePop.hidden = true;
          typeBtn?.setAttribute("aria-expanded", "false");
        }
      });

      $("#qrFontSize")?.addEventListener("input", (e) => {
        state.prefs.fontSize = Number(e.target.value) || 17;
        saveLocalPrefs();
        applyTypography();
      });
      $("#qrLineHeight")?.addEventListener("input", (e) => {
        state.prefs.lineHeight = Number(e.target.value) || 1.8;
        saveLocalPrefs();
        applyTypography();
      });
      PR.$$("#qrWidthSeg button").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.prefs.width = Number(btn.dataset.width) || 740;
          saveLocalPrefs();
          applyTypography();
        });
      });
      PR.$$("#qrFontSeg button").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.prefs.font = btn.dataset.font === "serif" ? "serif" : "sans";
          saveLocalPrefs();
          applyTypography();
        });
      });
      $("#qrAutoRead")?.addEventListener("change", (e) => {
        state.prefs.autoRead = Boolean(e.target.checked);
        saveLocalPrefs();
      });

      // 图片点击放大灯箱
      const lightbox = $("#qrImageLightbox");
      const lbImg = $("#qrLightboxImg");
      $("#qrArticleBody")?.addEventListener("click", (e) => {
        const img = e.target.closest("img");
        if (!img || !img.src || !lightbox || !lbImg) return;
        lbImg.src = img.src;
        lbImg.alt = img.alt || "";
        if (typeof lightbox.showModal === "function") lightbox.showModal();
      });
      lightbox?.addEventListener("click", () => {
        if (typeof lightbox.close === "function") lightbox.close();
      });

      // 键盘快捷键
      document.addEventListener("keydown", (e) => {
        if (!state.connected) return;
        const tag = (e.target?.tagName || "").toUpperCase();
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target?.isContentEditable) return;
        if (e.metaKey || e.ctrlKey || e.altKey) return;
        const k = e.key.toLowerCase();
        if (k === "j") { e.preventDefault(); stepEntry(1); }
        else if (k === "k") { e.preventDefault(); stepEntry(-1); }
        else if (k === "m") {
          const entry = currentEntry();
          if (entry) { e.preventDefault(); void toggleEntryRead(entry, !entry.unread, false); }
        } else if (k === "l") {
          const entry = currentEntry();
          if (entry) { e.preventDefault(); void toggleReadLater(entry); }
        } else if (k === "f") {
          if (currentEntry()?.url) { e.preventDefault(); void toggleFullText(); }
        } else if (k === "s") {
          if (currentEntry()) { e.preventDefault(); void saveCurrentEntry(false); }
        } else if (k === "v") {
          const url = currentEntry()?.url;
          if (url) { e.preventDefault(); window.open(url, "_blank", "noopener,noreferrer"); }
        } else if (k === "[") {
          e.preventDefault();
          toggleFeedsPane();
        } else if (k === "]") {
          e.preventDefault();
          toggleListPane();
        } else if (k === "z") {
          e.preventDefault();
          toggleZen();
        } else if (k === "r") {
          e.preventDefault();
          void loadStream(false, { refreshCounts: true });
        }
      });
    }

    function ensureServiceWorker() {
      if (typeof window === "undefined" || !window.isSecureContext) return;
      const sw = typeof navigator !== "undefined" ? navigator.serviceWorker : null;
      if (!sw || sw.controller) return;
      const register = () => { sw.register("/sw.js", { scope: "/", updateViaCache: "none" }).catch(() => {}); };
      if (document.readyState === "complete") register();
      else window.addEventListener?.("load", register, { once: true });
    }

    async function init() {
      applyTypography();
      bindEvents();
      ensureServiceWorker();
      const hydrated = hydrateFromSnapshot();
      try {
        await loadBootstrap(true, { silent: hydrated });
      } catch (err) {
        if (!hydrated) showAuthView(err.message);
        else showAlert(PR.t("当前处于离线模式，正在显示本机缓存的最近列表"));
      }
    }

    return {
      state,
      recentCache,
      init,
      submitLogin,
      submitCookieLogin,
      loadBootstrap,
      loadStream,
      selectStream,
      openEntry,
      toggleFullText,
      saveCurrentEntry,
      toggleEntryRead,
      toggleReadLater,
      toggleFeedsPane,
      toggleListPane,
      toggleZen,
      exitMobileReading,
      markStreamAllRead,
    };
  }

  PR.createQiReaderRecentCache = createRecentCache;
  PR.createQiReaderController = createController;
  if (!window.__QR_NO_AUTO_INIT__) {
    const controller = createController();
    PR.qireader = controller;
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => void controller.init());
    } else {
      void controller.init();
    }
  }
})(window.PR);
