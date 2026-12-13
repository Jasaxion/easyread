const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "../..");
const read = (file) => fs.readFileSync(path.join(root, "easyread/web", file), "utf8");

test("qireader.html loads real EasyRead assets in dependency order and library.html links to /qireader", () => {
  const html = read("qireader.html");
  for (const match of html.matchAll(/(?:src|href)="(\/web\/[^"?#]+)"/g)) {
    assert.ok(fs.existsSync(path.join(root, "easyread", match[1])), `missing asset: ${match[1]}`);
  }
  assert.ok(!html.includes("PaperRead"));
  assert.ok(!html.includes("paperread-mark.png"));
  assert.ok(!html.includes("qrMcpEnabled"));
  assert.ok(!/beta/i.test(html), "qireader.html must not contain Beta badge");
  assert.ok(!html.includes("qr-article-foot"), "save actions should live at the top of the article, not footer");
  assert.ok(!html.includes('class="brand"'), "qireader.html topbar should omit redundant EasyRead brand logo");
  assert.ok(!html.includes('class="crumb"'), "qireader.html topbar should omit redundant QiReader crumb label");
  assert.ok(html.includes('id="qrMobileBackBtn"'), "mobile reading view needs a back-to-list button");
  assert.ok(html.includes('class="qr-reader-bar-scroll"'), "reader bar actions should live inside dedicated scroll container");
  assert.ok(html.indexOf('id="qrMobileBackBtn"') < html.indexOf('class="qr-reader-bar-scroll"'), "mobile back button must stay pinned outside scrollable reader bar actions");
  assert.ok(html.indexOf('id="qrSaveBtn"') < html.indexOf('id="qrArticleBody"'), "save buttons must appear above article body");
  const css = read("css/qireader.css");
  assert.ok(/\.qr-topbar\s*\{[^}]*position:\s*relative;[^}]*inset:\s*auto;/s.test(css), "qr-topbar must override fixed base.css topbar so reader/list headers are never covered");
  assert.ok(/@media\s*\(max-width:\s*780px\)\s*\{[\s\S]*#qrListToggleBtn[\s\S]*\.qr-account-chip[\s\S]*display:\s*none\s*!important;/m.test(css), "mobile CSS must hide desktop-only list toggle and account chip");
  assert.ok(/@media\s*\(max-width:\s*780px\)\s*\{[\s\S]*\.qr-workspace:not\(\.qr-mobile-reading\)\s*\.qr-list-pane\s*\{\s*display:\s*flex;/m.test(css), "mobile list view must remain visible even if desktop hideList was persisted");
  const deps = [
    "common/i18n.js",
    "common/util.js",
    "common/confirm.js",
    "common/tabs-mode.js",
    "common/theme.js",
    "common/lang-toggle.js",
    "qireader/app.js",
  ];
  for (let i = 1; i < deps.length; i++) {
    assert.ok(html.indexOf(deps[i - 1]) < html.indexOf(deps[i]), `${deps[i - 1]} must precede ${deps[i]}`);
  }
  const libHtml = read("library.html");
  assert.ok(libHtml.includes('href="/qireader"'));
  assert.ok(libHtml.includes('class="btn icon line qr-rss-btn"'));
  assert.ok(!libHtml.includes('>QiReader</a>'), "library main screen should use RSS icon button instead of QiReader text");
});

test("PRTabsSession.qireader accepts local /qireader routes and rejects untrusted origins", () => {
  const code = read("js/common/tabs-session.js");
  const storage = new Map();
  const sandbox = {
    window: {},
    location: { origin: "http://localhost:8765" },
    URL,
    sessionStorage: {
      getItem: (k) => storage.get(k) || null,
      setItem: (k, v) => storage.set(k, v),
    },
  };
  vm.runInNewContext(code, sandbox);
  const sess = sandbox.window.PRTabsSession;
  const r1 = sess.qireader("/qireader");
  assert.equal(r1.id, "qireader");
  assert.equal(r1.url, "http://localhost:8765/qireader");
  const r2 = sess.qireader("/web/qireader.html");
  assert.equal(r2.id, "qireader");
  assert.equal(r2.url, "http://localhost:8765/web/qireader.html");
  assert.equal(sess.qireader("https://evil.example/qireader"), null);

  const cleaned = sess.clean({
    tabs: [
      { id: "qireader", url: "/qireader", title: "QiReader" },
      { id: "bad", url: "https://evil.example/qireader", title: "Bad" },
    ],
    active: "qireader",
    libraryUrl: "/",
  });
  assert.equal(cleaned.tabs.length, 1);
  assert.equal(cleaned.tabs[0].id, "qireader");
  assert.equal(cleaned.active, "qireader");
});

test("qireader/app.js handles login mode switch, feed rendering, entry auto-read, full-text and save-to-library", async () => {
  class MockEl {
    constructor(tag = "div", id = "") {
      this.tagName = tag.toUpperCase();
      this.id = id;
      this.hidden = false;
      this.disabled = false;
      this.value = "";
      this.checked = true;
      this.href = "#";
      this.src = "";
      this.alt = "";
      this.scrollTop = 0;
      this.dataset = {};
      this.attributes = new Map();
      this.listeners = new Map();
      this.children = [];
      this._text = "";
      this._html = "";
      this._classes = new Set();
      this.style = {
        props: {},
        setProperty: (k, v) => { this.style.props[k] = v; },
      };
      this.classList = {
        add: (c) => this._classes.add(c),
        remove: (c) => this._classes.delete(c),
        toggle: (c, v) => (v === undefined ? (this._classes.has(c) ? (this._classes.delete(c), false) : (this._classes.add(c), true)) : (v ? this._classes.add(c) : this._classes.delete(c), Boolean(v))),
        contains: (c) => this._classes.has(c),
      };
    }
    get textContent() { return this._text; }
    set textContent(v) { this._text = String(v); }
    get innerHTML() { return this._html; }
    set innerHTML(v) { this._html = String(v); if (!v) this.children = []; }
    get childNodes() { return this.children; }
    set className(v) { this._classes = new Set(String(v || "").split(/\s+/).filter(Boolean)); }
    get className() { return [...this._classes].join(" "); }
    setAttribute(k, v) { this.attributes.set(k, String(v)); }
    getAttribute(k) { return this.attributes.get(k); }
    addEventListener(ev, fn) {
      if (!this.listeners.has(ev)) this.listeners.set(ev, []);
      this.listeners.get(ev).push(fn);
    }
    append(...nodes) {
      for (const n of nodes) {
        if (n && n.isFragment) this.children.push(...n.children);
        else if (n) this.children.push(n);
      }
    }
    contains(target) { return target === this || this.children.includes(target); }
  }

  const ids = [
    "qrAlert", "qrLoadingView", "qrAuthView", "qrWorkspaceView", "qrAccountChip", "qrNavToggle",
    "qrListToggleBtn", "qrHostSelect", "qrAuthError", "qrLoginForm", "qrLoginSubmit", "qrEmailInput", "qrPasswordInput",
    "qrCookieInput", "qrCookieLoginBtn", "qrUserName", "qrUserHost", "qrAllBtn", "qrAllCount",
    "qrReadLaterBtn", "qrFeedFilter", "qrFeedsTree", "qrStreamTitle", "qrStreamMeta", "qrOrderBtn",
    "qrRefreshStreamBtn", "qrRefreshFeedsBtn", "qrMarkAllReadBtn", "qrEntryFilter", "qrEntryList",
    "qrLoadMoreWrap", "qrLoadMoreBtn", "qrLogoutBtn", "qrReaderBar", "qrReaderEmpty", "qrArticleView",
    "qrReaderScroll", "qrArticleFeed", "qrArticleAuthor", "qrArticleTime", "qrArticleTitle",
    "qrArticleAttachments", "qrArticleBody", "qrArticleSavedPill", "qrArticleFullTextPill",
    "qrReadToggleBtn", "qrReadLaterToggleBtn", "qrFullTextBtn", "qrSaveBtn", "qrSaveTranslateBtn",
    "qrOpenSavedLink", "qrOriginalLink", "qrMobileBackBtn",
    "qrZenBtn", "qrPrevBtn", "qrNextBtn", "qrDrawerBackdrop", "qrTypeBtn", "qrTypePopover",
    "qrFontSize", "qrFontSizeVal", "qrLineHeight", "qrLineHeightVal", "qrAutoRead",
    "qrImageLightbox", "qrLightboxImg",
  ];
  const byId = new Map(ids.map((id) => [id, new MockEl("div", id)]));
  const authTabs = ["password", "code", "cookie"].map((m) => {
    const b = new MockEl("button");
    b.dataset.authMode = m;
    return b;
  });
  const authPanels = ["password", "code", "cookie"].map((m) => {
    const p = new MockEl("div");
    p.dataset.panel = m;
    p.hidden = m !== "password";
    return p;
  });
  const filterBtns = ["unread", "all"].map((f) => {
    const b = new MockEl("button");
    b.dataset.filter = f;
    return b;
  });

  const apiCalls = [];
  const toasts = [];
  const lsStore = new Map();
  const PR = {
    t: (s, vars) => (vars ? s.replace(/\{(\w+)\}/g, (_, k) => String(vars[k])) : s),
    esc: (s) => String(s || ""),
    icon: () => "<svg/>",
    relTime: () => "刚刚",
    shortTime: () => "10月12日 12:00",
    $: (sel) => (sel.startsWith("#") ? byId.get(sel.slice(1)) || null : null),
    $$: (sel) => {
      if (sel === ".qr-auth-tabs .qr-tab") return authTabs;
      if (sel === ".qr-auth-panel") return authPanels;
      if (sel === "#qrFilterSeg button") return filterBtns;
      return [];
    },
    el: (tag, attrs) => {
      const e = new MockEl(tag);
      if (attrs) {
        for (const [k, v] of Object.entries(attrs)) {
          if (k === "class") e.className = v;
          else if (k === "text") e.textContent = v;
          else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
          else e.setAttribute(k, v);
        }
      }
      return e;
    },
    ls: {
      get: (k, d) => (lsStore.has(k) ? lsStore.get(k) : d),
      set: (k, v) => lsStore.set(k, v),
    },
    toast: (msg, action) => toasts.push({ msg, action }),
    navigateWorkspace: () => {},
    api: async (url, opts = {}) => {
      apiCalls.push({ url, method: opts.method || "GET", body: opts.body });
      if (url === "/api/qireader/status") {
        return { connected: true, host: "https://www.qireader.com.cn", token: "tok1" };
      }
      if (url.startsWith("/api/qireader/bootstrap")) {
        // Simulate JSON.parse returning distinct object instances in folders vs subscriptions.
        return JSON.parse(JSON.stringify({
          connected: true,
          token: "tok1",
          host: "https://www.qireader.com.cn",
          user: { id: "u1", name: "Shaoxiong" },
          allCategoryId: "c_all",
          allStreamId: "category-c_all",
          readLaterTagId: "t_rl",
          readLaterStreamId: "tag-t_rl",
          totalUnread: 1,
          folders: [{
            id: "f1",
            label: "AI",
            streamId: "category-f1",
            unreadCount: 1,
            subscriptions: [{ id: "s1", feedId: "feed_dm", title: "DeepMind Blog", streamId: "subscription-s1", unreadCount: 1 }],
          }],
          uncategorized: [],
          subscriptions: [{ id: "s1", feedId: "feed_dm", title: "DeepMind Blog", streamId: "subscription-s1", unreadCount: 1 }],
          tags: [],
          initialStream: {
            id: "category-c_all",
            end: true,
            entries: [{
              id: "e1",
              title: "Understanding Agents",
              summary: "Summary text",
              url: "https://deepmind.google/agents",
              author: "Team",
              publishedAt: 1797162336000,
              crawledAt: 1797164491262,
              timestamp: "1797164491262554121",
              unread: true,
              tagIds: [],
              subscriptionId: "",
              feedId: "feed_dm",
              savedPaperId: "",
              attachments: [],
            }],
          },
        }));
      }
      if (url === "/api/qireader/entries") {
        return { contents: { e1: "<p>Prefetched RSS body content</p>" } };
      }
      if (url.startsWith("/api/qireader/stream?")) {
        return {
          id: "category-c_all",
          end: true,
          entries: [{
            id: "e1",
            title: "Understanding Agents",
            summary: "Summary text",
            url: "https://deepmind.google/agents",
            author: "Team",
            publishedAt: 1797162336000,
            crawledAt: 1797164491262,
            timestamp: "1797164491262554121",
            unread: true,
            tagIds: [],
            subscriptionId: "",
            feedId: "feed_dm",
            savedPaperId: "",
            attachments: [],
          }],
        };
      }
      if (url.startsWith("/api/qireader/entry?")) {
        return { id: "e1", html: "<p>RSS body content</p>", savedPaperId: "" };
      }
      if (url === "/api/qireader/mark-read") return { ok: true };
      if (url === "/api/qireader/fulltext") return { html: "<p>Extracted full text body</p>", source: "oxyry" };
      if (url === "/api/qireader/save") return { id: "deadbeef1234", new: true, queued: false, reader_url: "/read/deadbeef1234" };
      throw new Error("Unexpected API: " + url);
    },
  };

  const sandbox = {
    window: { PR, __QR_NO_AUTO_INIT__: true, innerWidth: 1400, open: () => {} },
    document: {
      readyState: "complete",
      addEventListener: () => {},
      createDocumentFragment: () => ({ isFragment: true, children: [], append(...n) { this.children.push(...n); }, get childNodes() { return this.children; } }),
    },
    URL,
    URLSearchParams,
    console,
  };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(read("js/qireader/app.js"), sandbox);

  const ctrl = sandbox.window.PR.createQiReaderController();
  // 1. Init loads bootstrap + embedded initialStream + kicks off batch content prefetch.
  await ctrl.init();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(ctrl.state.connected, true);
  assert.equal(byId.get("qrWorkspaceView").hidden, false);
  assert.equal(byId.get("qrFeedsTree").children.length, 1);
  assert.equal(ctrl.state.entries.length, 1);
  assert.ok(apiCalls.some((c) => c.url === "/api/qireader/entries"));

  // 2. Selecting an unread entry resolves feed via origin.feedId, uses prefetched HTML immediately (0 extra /entry call),
  //    AND decrements BOTH the subscription AND parent folder unreadCount via surgical O(1) DOM patching
  //    without tearing down #qrFeedsTree or #qrEntryList DOM nodes!
  const treeNodeBefore = byId.get("qrFeedsTree").children[0];
  const cardNodeBefore = byId.get("qrEntryList").children[0];
  await ctrl.openEntry("e1");
  assert.equal(byId.get("qrFeedsTree").children[0], treeNodeBefore, "openEntry should patch badges in-place");
  assert.equal(byId.get("qrEntryList").children[0], cardNodeBefore, "openEntry should patch entry card in-place");
  assert.equal(ctrl.state.entries[0].unread, false);
  assert.equal(byId.get("qrArticleFeed").textContent, "DeepMind Blog");
  assert.equal(ctrl.state.subsById.get("s1").unreadCount, 0);
  assert.equal(ctrl.state.bootstrap.folders[0].unreadCount, 0);
  assert.equal(ctrl.state.bootstrap.folders[0].subscriptions[0].unreadCount, 0);
  assert.equal(byId.get("qrAllCount").hidden, true);
  assert.equal(byId.get("qrArticleBody").innerHTML, "<p>Prefetched RSS body content</p>");
  assert.ok(!apiCalls.some((c) => c.url.startsWith("/api/qireader/entry?")));
  assert.ok(apiCalls.some((c) => c.url === "/api/qireader/mark-read"));

  // 2b. Independent collapsible panes (feeds sidebar & article list) toggle cleanly on desktop.
  ctrl.toggleFeedsPane();
  assert.equal(byId.get("qrWorkspaceView").classList.contains("qr-hide-feeds"), true);
  ctrl.toggleListPane();
  assert.equal(byId.get("qrWorkspaceView").classList.contains("qr-hide-list"), true);
  ctrl.toggleFeedsPane();
  assert.equal(byId.get("qrWorkspaceView").classList.contains("qr-hide-feeds"), false);
  assert.equal(byId.get("qrWorkspaceView").classList.contains("qr-hide-list"), true);

  // 3. Mark-all-read preserves full 19-digit timestamp cursor without IEEE-754 precision loss.
  await ctrl.markStreamAllRead();
  const markAllCall = apiCalls.filter((c) => c.url === "/api/qireader/mark-read").pop();
  assert.equal(markAllCall.body.as_of, "1797164491262554121");

  // 4. Full-text toggle fetches full text and toggles cleanly back to prefetched RSS HTML.
  await ctrl.toggleFullText();
  assert.equal(ctrl.state.showingFullText, true);
  assert.equal(byId.get("qrArticleBody").innerHTML, "<p>Extracted full text body</p>");
  await ctrl.toggleFullText();
  assert.equal(ctrl.state.showingFullText, false);
  assert.equal(byId.get("qrArticleBody").innerHTML, "<p>Prefetched RSS body content</p>");

  // 5. Explicit "保存到文献库" updates savedPaperId and reveals /read/<id> link.
  await ctrl.saveCurrentEntry(false);
  assert.equal(ctrl.state.entries[0].savedPaperId, "deadbeef1234");
  assert.equal(byId.get("qrOpenSavedLink").hidden, false);
  assert.equal(byId.get("qrOpenSavedLink").href, "/read/deadbeef1234");
  assert.ok(toasts.some((t) => t.msg.includes("已保存到文献库")));

  // 6. Snapshot stored in localStorage allows a second controller to hydrate workspace synchronously
  //    before the network bootstrap finishes (Instant First-Paint SWR).
  assert.ok(lsStore.get("easyread-qireader-snap")?.connected === true);
  const ctrl2 = sandbox.window.PR.createQiReaderController();
  let resolveSlowBoot;
  const origApi = PR.api;
  PR.api = (url, opts) => {
    if (url.startsWith("/api/qireader/bootstrap")) {
      return new Promise((resolve) => { resolveSlowBoot = () => resolve(origApi(url, opts)); });
    }
    return origApi(url, opts);
  };
  const initPromise = ctrl2.init();
  assert.equal(ctrl2.state.connected, true);
  assert.equal(ctrl2.state.entries.length, 1);
  assert.equal(byId.get("qrWorkspaceView").hidden, false);
  resolveSlowBoot();
  await initPromise;
  PR.api = origApi;
});

test("common/features.js registers qireader_mcp with default OFF (false)", () => {
  const sandbox = {
    window: {
      PR: {
        t: (s) => s,
        ls: { get: (_, d) => d, set: () => {} },
      },
    },
  };
  vm.runInNewContext(read("js/common/features.js"), sandbox);
  const entry = sandbox.window.PR.FEATURES.find((f) => f[0] === "qireader_mcp");
  assert.ok(entry, "qireader_mcp feature entry should exist");
  assert.equal(entry[2], false, "qireader_mcp must default to false");
  assert.equal(sandbox.window.PR.feature("qireader_mcp"), false);
});

test("qireader/app.js drains all 30+ prefetched bodies and preserves multi-page pagination during silent revalidation", async () => {
  class MiniEl {
    constructor(tag = "div") {
      this.tagName = tag.toUpperCase();
      this.hidden = false;
      this.disabled = false;
      this.value = "";
      this.checked = true;
      this.scrollTop = 0;
      this.dataset = {};
      this.children = [];
      this._text = "";
      this._html = "";
      this._classes = new Set();
      this.style = { setProperty: () => {} };
      this.classList = {
        add: (c) => this._classes.add(c),
        remove: (c) => this._classes.delete(c),
        toggle: (c, v) => (v ? this._classes.add(c) : this._classes.delete(c)),
        contains: (c) => this._classes.has(c),
      };
    }
    get textContent() { return this._text; }
    set textContent(v) { this._text = String(v); }
    get innerHTML() { return this._html; }
    set innerHTML(v) { this._html = String(v); if (!v) this.children = []; }
    get childNodes() { return this.children; }
    setAttribute() {}
    addEventListener() {}
    append(...nodes) {
      for (const n of nodes) {
        if (n && n.isFragment) this.children.push(...n.children);
        else if (n) this.children.push(n);
      }
    }
  }
  const makeEntries = (start, count) => Array.from({ length: count }, (_, idx) => {
    const n = start + idx;
    return {
      id: "e" + n,
      title: "Article " + n,
      summary: "Summary " + n,
      url: "https://example.com/" + n,
      author: "Author",
      publishedAt: 1797162336000 - n * 1000,
      timestamp: String(2000000 - n),
      unread: true,
      tagIds: [],
      subscriptionId: "s1",
      feedId: "f1",
      savedPaperId: "",
      attachments: [],
    };
  });
  const page1 = makeEntries(1, 30);
  const page2 = makeEntries(31, 30);
  const batchSizes = [];
  const els = new Map();
  const getEl = (id) => {
    if (!els.has(id)) els.set(id, new MiniEl());
    return els.get(id);
  };
  const lsStore = new Map();
  const PR = {
    t: (s, vars) => (vars ? s.replace(/\{(\w+)\}/g, (_, k) => String(vars[k])) : s),
    esc: (s) => String(s || ""),
    icon: () => "<svg/>",
    relTime: () => "刚刚",
    shortTime: () => "10月12日",
    $: (sel) => (sel.startsWith("#") ? getEl(sel.slice(1)) : null),
    $$: () => [],
    el: (tag) => new MiniEl(tag),
    ls: { get: (k, d) => (lsStore.has(k) ? lsStore.get(k) : d), set: (k, v) => lsStore.set(k, v) },
    toast: () => {},
    navigateWorkspace: () => {},
    api: async (url, opts = {}) => {
      if (url.startsWith("/api/qireader/bootstrap")) {
        return {
          connected: true,
          token: "t1",
          host: "https://www.qireader.com.cn",
          user: { id: "u1", name: "User" },
          allCategoryId: "c_all",
          allStreamId: "category-c_all",
          readLaterTagId: "t_rl",
          readLaterStreamId: "tag-t_rl",
          totalUnread: 60,
          folders: [{ id: "f1", label: "Tech", streamId: "category-f1", unreadCount: 60, subscriptions: [{ id: "s1", feedId: "f1", title: "Feed", streamId: "subscription-s1", unreadCount: 60 }] }],
          uncategorized: [],
          subscriptions: [{ id: "s1", feedId: "f1", title: "Feed", streamId: "subscription-s1", unreadCount: 60 }],
          tags: [],
          initialStream: { id: "category-c_all", end: false, entries: page1.map((e) => ({ ...e })) },
        };
      }
      if (url.startsWith("/api/qireader/stream?")) {
        if (url.includes("olderThan=")) {
          return { id: "category-c_all", end: true, entries: page2.map((e) => ({ ...e })) };
        }
        return { id: "category-c_all", end: false, entries: page1.map((e) => ({ ...e })) };
      }
      if (url === "/api/qireader/entries") {
        const items = opts.body.entries || [];
        batchSizes.push(items.length);
        return { contents: Object.fromEntries(items.map((x) => [x.id, "<p>Body " + x.id + "</p>"])) };
      }
      if (url === "/api/qireader/mark-read") return { ok: true };
      throw new Error("Unexpected API: " + url);
    },
  };
  const sandbox = {
    window: { PR, __QR_NO_AUTO_INIT__: true, innerWidth: 1400, open: () => {} },
    document: {
      readyState: "complete",
      addEventListener: () => {},
      createDocumentFragment: () => ({ isFragment: true, children: [], append(...n) { this.children.push(...n); }, get childNodes() { return this.children; } }),
    },
    URL,
    URLSearchParams,
    console,
  };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(read("js/qireader/app.js"), sandbox);

  const ctrl = sandbox.window.PR.createQiReaderController();
  await ctrl.init();
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));

  // 1. All 30 articles in page 1 were drained sequentially (8 urgent + 20 + 2 = 30, zero dropped!).
  assert.deepEqual(batchSizes, [8, 20, 2]);
  assert.equal(ctrl.state.rssHtmlById.size, 30);
  assert.equal(ctrl.state.rssHtmlById.get("e30"), "<p>Body e30</p>");

  // 2. Mark e1 read, append page 2 (total 60 articles), switch to another stream and back:
  //    silent background revalidation MUST keep all 60 paginated articles AND keep e1 marked read!
  await ctrl.openEntry("e1");
  await ctrl.loadStream(true);
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));
  assert.equal(ctrl.state.entries.length, 60);
  assert.equal(ctrl.state.rssHtmlById.size, 60);

  await ctrl.selectStream("category-f1", "Tech", "category", "f1");
  await ctrl.selectStream("category-c_all", "全部文章", "all", "c_all");
  assert.equal(ctrl.state.entries.length, 60, "silent revalidation must never truncate paginated articles");
  assert.equal(ctrl.state.entries.find((e) => e.id === "e1").unread, false, "local read state must survive silent revalidation");
});

test("createQiReaderRecentCache enforces fixed stream count & 2 MB body byte LRU caps and clears cleanly", async () => {
  const sandbox = { window: { PR: {}, __QR_NO_AUTO_INIT__: true }, document: { readyState: "complete", addEventListener: () => {} }, console };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(read("js/qireader/app.js"), sandbox);

  const backend = { streams: new Map(), bodies: new Map() };
  const cache = sandbox.window.PR.createQiReaderRecentCache(backend);

  // 1. Writing 20 streams evicts oldest beyond cap of 16.
  for (let i = 1; i <= 20; i++) {
    await cache.putStream("s-" + i, [{ id: "e-" + i, title: "T" + i }], false);
    backend.streams.get("s-" + i).at = i * 1000;
  }
  await cache.putStream("s-21", [{ id: "e-21", title: "T21" }], true);
  assert.ok(backend.streams.size <= 16, `expected <= 16 streams, got ${backend.streams.size}`);
  assert.equal(await cache.getStream("s-1"), null, "oldest stream should be evicted");
  assert.ok((await cache.getStream("s-21"))?.entries[0].id === "e-21");

  // 2. Oversized single body (> 120 KB) is rejected; total stored bodies never exceed 40 items or 2 MB.
  await cache.putBody("huge", "x".repeat(130 * 1024));
  assert.equal(await cache.getBody("huge"), null);
  const body50k = "<p>" + "a".repeat(48 * 1024) + "</p>";
  for (let i = 1; i <= 30; i++) {
    await cache.putBody("b-" + i, body50k);
    if (backend.bodies.has("b-" + i)) backend.bodies.get("b-" + i).at = i * 1000;
  }
  const totalBytes = Array.from(backend.bodies.values()).reduce((sum, r) => sum + r.bytes, 0);
  assert.ok(totalBytes <= 2 * 1024 * 1024, `total body bytes ${totalBytes} exceeded 2 MB cap`);
  assert.ok(backend.bodies.size <= 40);
  assert.ok(await cache.getBody("b-30"));

  // 3. Clear removes all cached streams and bodies.
  await cache.clear();
  assert.equal(backend.streams.size, 0);
  assert.equal(backend.bodies.size, 0);
});

test("qireader/app.js supports mobile swipe-to-list, history back, guarded scrolling, and drawer swipe", async () => {
  class TouchEl {
    constructor(tag = "div", id = "") {
      this.tagName = tag.toUpperCase();
      this.id = id;
      this.hidden = false;
      this.disabled = false;
      this.value = "";
      this.checked = true;
      this.scrollTop = 0;
      this.scrollWidth = 0;
      this.clientWidth = 0;
      this.parentElement = null;
      this.dataset = {};
      this.listeners = new Map();
      this.children = [];
      this._text = "";
      this._html = "";
      this._classes = new Set();
      this.style = { setProperty: () => {} };
      this.classList = {
        add: (c) => this._classes.add(c),
        remove: (c) => this._classes.delete(c),
        toggle: (c, v) => (v === undefined ? (this._classes.has(c) ? (this._classes.delete(c), false) : (this._classes.add(c), true)) : (v ? this._classes.add(c) : this._classes.delete(c), Boolean(v))),
        contains: (c) => this._classes.has(c),
      };
    }
    get textContent() { return this._text; }
    set textContent(v) { this._text = String(v); }
    get innerHTML() { return this._html; }
    set innerHTML(v) { this._html = String(v); if (!v) this.children = []; }
    get childNodes() { return this.children; }
    setAttribute() {}
    addEventListener(ev, fn) {
      if (!this.listeners.has(ev)) this.listeners.set(ev, []);
      this.listeners.get(ev).push(fn);
    }
    emit(ev, payload) {
      for (const fn of this.listeners.get(ev) || []) fn(payload);
    }
    append(...nodes) {
      for (const n of nodes) {
        if (n && n.isFragment) this.children.push(...n.children);
        else if (n) { n.parentElement = this; this.children.push(n); }
      }
    }
    contains(target) { return target === this || this.children.includes(target); }
  }

  const els = new Map();
  const getEl = (id) => {
    if (!els.has(id)) els.set(id, new TouchEl("div", id));
    return els.get(id);
  };
  const winListeners = new Map();
  let now = 10000;
  let selectionText = "";
  const historyEvents = [];
  const historyApi = {
    pushState: (state) => { historyEvents.push({ type: "push", state }); },
    back: () => {
      historyEvents.push({ type: "back" });
      for (const fn of winListeners.get("popstate") || []) fn({});
    },
  };

  const PR = {
    t: (s, vars) => (vars ? s.replace(/\{(\w+)\}/g, (_, k) => String(vars[k])) : s),
    esc: (s) => String(s || ""),
    icon: () => "<svg/>",
    relTime: () => "刚刚",
    shortTime: () => "10月12日",
    $: (sel) => (sel.startsWith("#") ? getEl(sel.slice(1)) : null),
    $$: () => [],
    el: (tag) => new TouchEl(tag),
    ls: { get: (_, d) => d, set: () => {} },
    toast: () => {},
    navigateWorkspace: () => {},
    api: async (url) => {
      if (url.startsWith("/api/qireader/bootstrap")) {
        return {
          connected: true,
          token: "tok1",
          host: "https://www.qireader.com.cn",
          user: { id: "u1", name: "MobileUser" },
          allCategoryId: "c_all",
          allStreamId: "category-c_all",
          readLaterTagId: "t_rl",
          readLaterStreamId: "tag-t_rl",
          totalUnread: 2,
          folders: [],
          uncategorized: [{ id: "s1", feedId: "f1", title: "Feed", streamId: "subscription-s1", unreadCount: 2 }],
          subscriptions: [{ id: "s1", feedId: "f1", title: "Feed", streamId: "subscription-s1", unreadCount: 2 }],
          tags: [],
          initialStream: {
            id: "category-c_all",
            end: true,
            entries: [
              { id: "e1", title: "One", summary: "S1", url: "https://example.com/1", unread: false, tagIds: [], subscriptionId: "s1", feedId: "f1", attachments: [] },
              { id: "e2", title: "Two", summary: "S2", url: "https://example.com/2", unread: false, tagIds: [], subscriptionId: "s1", feedId: "f1", attachments: [] },
            ],
          },
        };
      }
      if (url === "/api/qireader/entries") {
        return { contents: { e1: "<p>Body 1</p>", e2: "<p>Body 2</p>" } };
      }
      if (url.startsWith("/api/qireader/stream?")) {
        return { id: "category-c_all", end: true, entries: [] };
      }
      return { ok: true };
    },
  };

  class MockDate extends Date {
    static now() { return now; }
  }

  const sandbox = {
    Date: MockDate,
    window: {
      PR,
      __QR_NO_AUTO_INIT__: true,
      innerWidth: 375,
      history: historyApi,
      getSelection: () => ({ toString: () => selectionText }),
      getComputedStyle: (node) => ({ overflowX: node.overflowX || "visible" }),
      addEventListener: (ev, fn) => {
        if (!winListeners.has(ev)) winListeners.set(ev, []);
        winListeners.get(ev).push(fn);
      },
      open: () => {},
    },
    document: {
      readyState: "complete",
      addEventListener: () => {},
      createDocumentFragment: () => ({ isFragment: true, children: [], append(...n) { this.children.push(...n); }, get childNodes() { return this.children; } }),
    },
    URL,
    URLSearchParams,
    console,
  };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(read("js/qireader/app.js"), sandbox);

  const ctrl = sandbox.window.PR.createQiReaderController();
  await ctrl.init();
  const ws = getEl("qrWorkspaceView");
  const readerPane = getEl("qrReaderPane");
  const feedsPane = getEl("qrFeedsPane");
  const bodyNode = new TouchEl("p");
  bodyNode.parentElement = readerPane;

  const dispatchSwipe = (el, target, x0, y0, x1, y1, opts = {}) => {
    const startT = now;
    el.emit("touchstart", { target, touches: opts.startTouches || [{ clientX: x0, clientY: y0 }] });
    now = startT + (opts.moveDelay ?? 40);
    el.emit("touchmove", { target, touches: opts.moveTouches || [{ clientX: (x0 + x1) / 2, clientY: (y0 + y1) / 2 }] });
    now = startT + (opts.duration ?? 140);
    el.emit("touchend", { target, changedTouches: [{ clientX: x1, clientY: y1 }] });
  };

  // 1. Opening e1 enters mobile reading and pushes history once; stepping to e2 does not push a second history state.
  await ctrl.openEntry("e1");
  assert.equal(ws.classList.contains("qr-mobile-reading"), true);
  assert.equal(historyEvents.filter((h) => h.type === "push").length, 1);
  await ctrl.openEntry("e2");
  assert.equal(historyEvents.filter((h) => h.type === "push").length, 1);

  // 2. Vertical scroll, multi-touch pinch, long-press hold, active selection, and table/pre/bar horizontal scrolls do NOT exit reading.
  dispatchSwipe(readerPane, bodyNode, 220, 400, 200, 290);
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "vertical scroll must not exit reading");

  dispatchSwipe(readerPane, bodyNode, 260, 300, 140, 305, {
    moveTouches: [{ clientX: 200, clientY: 300 }, { clientX: 180, clientY: 320 }],
  });
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "multi-touch pinch must not exit reading");

  dispatchSwipe(readerPane, bodyNode, 260, 300, 140, 302, { moveDelay: 420, duration: 500 });
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "long-press hold must not exit reading");

  selectionText = "selected quote";
  dispatchSwipe(readerPane, bodyNode, 260, 300, 140, 302);
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "active text selection must not exit reading");
  selectionText = "";

  const tableEl = new TouchEl("table");
  tableEl.parentElement = readerPane;
  const tdEl = new TouchEl("td");
  tdEl.parentElement = tableEl;
  dispatchSwipe(readerPane, tdEl, 260, 300, 140, 302);
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "swipe inside table must not exit reading");

  const preEl = new TouchEl("pre");
  preEl.parentElement = readerPane;
  dispatchSwipe(readerPane, preEl, 260, 300, 140, 302);
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "swipe inside pre must not exit reading");

  const barEl = getEl("qrReaderBar");
  barEl.parentElement = readerPane;
  dispatchSwipe(readerPane, barEl, 260, 40, 140, 42);
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "swipe inside reader bar must not exit reading");

  // 3. Left-swipe returns to article list and pops pushed history state.
  dispatchSwipe(readerPane, bodyNode, 280, 320, 184, 326);
  assert.equal(ws.classList.contains("qr-mobile-reading"), false, "left-swipe should return to article list");
  assert.equal(historyEvents.filter((h) => h.type === "back").length, 1);

  // 4. Right-swipe also returns to article list cleanly.
  await ctrl.openEntry("e1");
  assert.equal(ws.classList.contains("qr-mobile-reading"), true);
  dispatchSwipe(readerPane, bodyNode, 60, 320, 156, 315);
  assert.equal(ws.classList.contains("qr-mobile-reading"), false, "right-swipe should also return to article list");

  // 5. OS / browser popstate returns to article list without calling history.back() again.
  await ctrl.openEntry("e1");
  const backCountBefore = historyEvents.filter((h) => h.type === "back").length;
  for (const fn of winListeners.get("popstate") || []) fn({});
  assert.equal(ws.classList.contains("qr-mobile-reading"), false, "popstate should exit mobile reading");
  assert.equal(historyEvents.filter((h) => h.type === "back").length, backCountBefore);

  // 6. Clicking #qrMobileBackBtn returns to list, and #qrNavToggle opens feeds drawer even while reading.
  await ctrl.openEntry("e1");
  getEl("qrNavToggle").emit("click", {});
  assert.equal(ws.classList.contains("qr-drawer-open"), true, "menu button should toggle feeds drawer while reading on mobile");
  assert.equal(ws.classList.contains("qr-mobile-reading"), true, "menu button should not unexpectedly discard article view");
  dispatchSwipe(feedsPane, feedsPane, 220, 260, 140, 264);
  assert.equal(ws.classList.contains("qr-drawer-open"), false, "left-swipe on drawer should close mobile drawer");

  getEl("qrMobileBackBtn").emit("click", {});
  assert.equal(ws.classList.contains("qr-mobile-reading"), false, "mobile back button click should return to list");
});
