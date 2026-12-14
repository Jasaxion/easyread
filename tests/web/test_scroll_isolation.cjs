const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "../..");
const read = (file) => fs.readFileSync(path.join(root, "easyread/web", file), "utf8");

test("sidebars, AI chat, drawers, dialogs, and split panes declare overscroll-behavior: contain", () => {
  const checks = [
    ["css/reader-chat.css", /\.ch-scroll\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-chat.css", /\.ch-list\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-chat.css", /#chatInput\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-chat.css", /\.ch-menu\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-panels.css", /\.drawer-body\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-panels.css", /\.np-list\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-panels.css", /#paperNote\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/paper-note-editor.css", /\.pn-rich-pane\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-research.css", /\.research-v2-body\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/reader-dock.css", /\.dock-resource\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/workspaces.css", /\.ws-messages\{[^}]*overscroll-behavior:contain/s],
    ["css/workspaces.css", /\.ws-tree,\.ws-papers\{[^}]*overscroll-behavior:contain/s],
    ["css/library.css", /\.side\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/library.css", /\.detail\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/qireader.css", /\.qr-feeds-tree\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/qireader.css", /\.qr-entry-list\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/qireader.css", /\.qr-reader-scroll\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/base.css", /\.dialog\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/base.css", /\.menu-list\s*\{[^}]*overscroll-behavior:\s*contain/s],
    ["css/dropdown.css", /\.pr-dropdown-menu\s*\{[^}]*overscroll-behavior:\s*contain/s],
  ];
  for (const [file, pattern] of checks) {
    assert.match(read(file), pattern, `${file} missing expected overscroll-behavior: contain`);
  }
});

test("PR.shouldPreventIsolatedWheel traps sidebar/chat/input boundary wheel leaks without blocking main article or inner scrolling", () => {
  class MockNode {
    constructor(opts = {}) {
      this.nodeType = opts.nodeType ?? 1;
      this.tagName = (opts.tagName || "DIV").toUpperCase();
      this.id = opts.id || "";
      this.classes = new Set(opts.classes || []);
      this.parentElement = opts.parent || null;
      this.style = {
        overflowX: opts.overflowX || "visible",
        overflowY: opts.overflowY || "visible",
      };
      this.scrollTop = opts.scrollTop || 0;
      this.scrollHeight = opts.scrollHeight || 0;
      this.clientHeight = opts.clientHeight || 0;
      this.scrollLeft = opts.scrollLeft || 0;
      this.scrollWidth = opts.scrollWidth || 0;
      this.clientWidth = opts.clientWidth || 0;
      this.disabled = Boolean(opts.disabled);
    }
    matchesToken(tok) {
      const t = tok.trim();
      if (!t || t.includes(":has(")) return false;
      if (t.startsWith("#")) return this.id === t.slice(1);
      if (t.startsWith(".")) return this.classes.has(t.slice(1));
      return this.tagName === t.toUpperCase();
    }
    closest(selectorList) {
      const tokens = String(selectorList).split(",");
      let cur = this;
      while (cur) {
        if (tokens.some((tok) => cur.matchesToken(tok))) return cur;
        cur = cur.parentElement;
      }
      return null;
    }
  }

  let wheelHandler = null;
  const sandbox = {
    window: {
      PR: { t: (s) => s, lang: "zh-CN", icon: () => "" },
      getComputedStyle: (el) => el.style,
      addEventListener: () => {},
      innerHeight: 800,
      innerWidth: 1280,
      matchMedia: () => ({ matches: false }),
    },
    document: {
      addEventListener: (ev, fn) => { if (ev === "wheel") wheelHandler = fn; },
      createElement: () => ({}),
      querySelector: () => null,
      querySelectorAll: () => [],
      documentElement: { dataset: {} },
    },
    console,
    setTimeout,
    clearTimeout,
  };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(read("js/common/util.js"), sandbox);
  const { shouldPreventIsolatedWheel } = sandbox.window.PR;
  assert.equal(typeof shouldPreventIsolatedWheel, "function");
  assert.equal(typeof wheelHandler, "function");

  // Main paper & hover toolbar: never blocked.
  const paper = new MockNode({ id: "paper" });
  const blk = new MockNode({ classes: ["blk"], parent: paper });
  const blockbar = new MockNode({ id: "blockbar", classes: ["popover"], parent: paper });
  assert.equal(shouldPreventIsolatedWheel({ target: blk, deltaY: 120 }), false);
  assert.equal(shouldPreventIsolatedWheel({ target: blockbar, deltaY: 120 }), false);

  // AI chat panel (#chatpanel) with header, scrollable .ch-scroll, horizontal-only <pre>, and compose footer.
  const chatpanel = new MockNode({ id: "chatpanel", classes: ["side-panel"] });
  const chHead = new MockNode({ classes: ["ch-head"], parent: chatpanel });
  const chScroll = new MockNode({
    classes: ["ch-scroll"],
    parent: chatpanel,
    overflowY: "auto",
    clientHeight: 500,
    scrollHeight: 1400,
    scrollTop: 200,
  });
  const pre = new MockNode({
    tagName: "pre",
    parent: chScroll,
    overflowX: "auto",
    overflowY: "hidden",
    clientWidth: 320,
    scrollWidth: 800,
    scrollLeft: 0,
  });
  const msgText = new MockNode({ nodeType: 3, parent: pre });
  const chCompose = new MockNode({ classes: ["ch-compose"], parent: chatpanel });
  const chatInput = new MockNode({
    id: "chatInput",
    parent: chCompose,
    overflowY: "auto",
    clientHeight: 120,
    scrollHeight: 300,
    scrollTop: 0,
  });

  // 1. Mid-scroll in .ch-scroll: allow native scroll in both directions.
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: 100 }), false);
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: -100 }), false);

  // 2. Ctrl/Meta zoom or already-handled wheel events: never interfere.
  assert.equal(shouldPreventIsolatedWheel({ target: chHead, deltaY: 100, ctrlKey: true }), false);
  assert.equal(shouldPreventIsolatedWheel({ target: chHead, deltaY: 100, defaultPrevented: true }), false);

  // 3. At top or bottom of .ch-scroll: prevent leaking to main paper!
  chScroll.scrollTop = 0;
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: -100 }), true, "at top scrolling up must not leak");
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: 100 }), false, "at top scrolling down should scroll chat");

  chScroll.scrollTop = 900; // 900 + 500 === 1400
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: 100 }), true, "at bottom scrolling down must not leak");
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: -100 }), false, "at bottom scrolling up should scroll chat");

  // 4. Short/empty chat (no scrollbar yet): wheeling anywhere in #chatpanel must not scroll main paper!
  chScroll.scrollHeight = 480;
  chScroll.scrollTop = 0;
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: 100 }), true, "short chat must not leak down");
  assert.equal(shouldPreventIsolatedWheel({ target: chScroll, deltaY: -100 }), true, "short chat must not leak up");

  // 5. Non-scrollable header/composer inside #chatpanel: must not leak to main paper!
  assert.equal(shouldPreventIsolatedWheel({ target: chHead, deltaY: 120 }), true);
  assert.equal(shouldPreventIsolatedWheel({ target: chCompose, deltaY: 120 }), true);

  // 6. Vertical wheel over horizontal-only <pre> delegates to .ch-scroll; horizontal/Shift+wheel scrolls <pre> until its edge.
  chScroll.scrollHeight = 1400;
  chScroll.scrollTop = 200;
  assert.equal(shouldPreventIsolatedWheel({ target: msgText, deltaY: 80, deltaX: 0 }), false, "vertical wheel over <pre> scrolls .ch-scroll");
  chScroll.scrollTop = 900;
  assert.equal(shouldPreventIsolatedWheel({ target: msgText, deltaY: 80, deltaX: 2 }), true, "diagonal wobble over <pre> when .ch-scroll is at bottom must not leak");
  assert.equal(shouldPreventIsolatedWheel({ target: pre, deltaY: 80, deltaX: 0, shiftKey: true }), false, "Shift+wheel right scrolls wide <pre>");
  assert.equal(shouldPreventIsolatedWheel({ target: pre, deltaY: -80, deltaX: 0, shiftKey: true }), true, "Shift+wheel left at scrollLeft=0 stops cleanly");
  pre.scrollLeft = 480; // 480 + 320 === 800
  assert.equal(shouldPreventIsolatedWheel({ target: pre, deltaX: 60, deltaY: 0 }), true, "horizontal wheel past <pre> right edge stops cleanly");

  // 7. Overflowing #chatInput owns its own scrollbar and stops at its top/bottom boundary.
  chatInput.scrollTop = 0;
  assert.equal(shouldPreventIsolatedWheel({ target: chatInput, deltaY: 60 }), false);
  assert.equal(shouldPreventIsolatedWheel({ target: chatInput, deltaY: -60 }), true);
  chatInput.scrollTop = 180; // 180 + 120 === 300
  assert.equal(shouldPreventIsolatedWheel({ target: chatInput, deltaY: 60 }), true);

  // 8. Live document wheel listener calls preventDefault() when prevented.
  let prevented = false;
  wheelHandler({ target: chHead, deltaY: 100, preventDefault: () => { prevented = true; } });
  assert.equal(prevented, true);
});
