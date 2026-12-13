/* 功能开关和快捷键（文献库页、阅读页、设置共用）。
   存在本机 prefs.json：ui.features（哪些功能开着）、ui.keys_on（快捷键总开关）、keys（改过的键位）。
   浏览器 localStorage 里留一份缓存，打开页面时先用缓存，服务端的到了再以服务端为准。 */
(function (PR) {
  "use strict";

  /* [id, 名字, 默认开关, 说明] */
  PR.FEATURES = [
    ["task_notifications", PR.t("显示通知胶囊"), true, PR.t("汇总进行中和近期结束的任务；关闭只隐藏胶囊，不停止任务或清除通知")],
    ["multi_tabs", PR.t("多标签阅读"), true, PR.t("在同一窗口用标签管理文献库、论文和研究项目")],
    ["whiteboard", PR.t("白板"), true, PR.t("按需创建论文白板，绘图、导入导出及引用正文笔记")],
    ["ipad_ink", PR.t("iPad 手写优化"), true, PR.t("仅在 iPad Safari 优化笔迹预览与手指拖动；关闭后使用原行为，下次手势生效")],
    ["offline_reading", PR.t("自动保存离线正文"), true, PR.t("保存最近阅读的正文和笔记，不下载原 PDF；可在离线管理中清理")],
    ["research", PR.t("研究"), true, PR.t("阅读页的研究面板、侧栏入口和研究快捷键")],
    ["category_suggestions", PR.t("翻译后建议分类"), false, PR.t("每篇额外调用一次模型，确认建议后才加入分类")],
    ["chat", PR.t("问 AI"), true, PR.t("在阅读页点「侧栏」→「+」→「问 AI」。也可以从段落、选中文字或笔记卡片提问。")],
    ["edit", PR.t("改译文"), true, PR.t("段落操作条里的“改译文”（也可以双击段落）")],
    ["en", PR.t("展开英文原文"), true, PR.t("段落操作条里的“原文”")],
    ["pages", PR.t("原页面板"), true, PR.t("右上角“原页”，对照 PDF 原页")],
    ["interactiveWeb", PR.t("交互阅读"), true, PR.t("在桌面阅读器打开在线网页并显示译文")],
    ["retranslate", PR.t("让模型重译一段"), false, PR.t("会花 token，容易误点，默认关；开了之后在段落的“⋯”菜单里")],
    ["autohide_tabs", PR.t("自动隐藏多标签页"), false, PR.t("移出标签列时自动收合，鼠标移至顶部边缘时滑出，提供更开阔的阅读视野")],
    ["qireader_mcp", PR.t("研究空间 QiReader 订阅检索（MCP）"), false, PR.t("默认关闭；开启后研究空间中的 Agent 可通过只读 MCP 工具按分类或标签搜索和阅读你的 QiReader 文章")],
  ];
  /* [id, 名字, 默认键, 分组, 依赖的功能] */
  PR.KEY_ACTIONS = [
    ["research", PR.t("研究"), "r", PR.t("面板"), "research"],
    ["inkToggle", PR.t("切换手写"), "w", PR.t("手写工具")], ["inkEraser", PR.t("切换橡皮擦"), "x", PR.t("手写工具")],
    ["stickerToggle", PR.t("贴纸素材库"), "s", PR.t("手写工具")],
    ["next", PR.t("下一段"), "j", PR.t("阅读")], ["prev", PR.t("上一段"), "k", PR.t("阅读")],
    ["mode", PR.t("单语 / 双语"), "b", PR.t("阅读")], ["toc", PR.t("目录"), "t", PR.t("阅读")],
    ["fontUp", PR.t("字号变大"), "=", PR.t("阅读")], ["fontDown", PR.t("字号变小"), "-", PR.t("阅读")], ["fontReset", PR.t("恢复默认字号"), "0", PR.t("阅读")],
    ["notes", PR.t("笔记面板"), "m", PR.t("面板")], ["chat", PR.t("问 AI（带当前段）"), "a", PR.t("面板"), "chat"],
    ["pages", PR.t("原页面板"), "o", PR.t("面板"), "pages"], ["pagePrev", PR.t("原页上一页"), "[", PR.t("面板"), "pages"], ["pageNext", PR.t("原页下一页"), "]", PR.t("面板"), "pages"],
    ["note", PR.t("给当前段写笔记"), "n", PR.t("当前段")], ["question", PR.t("给当前段提问"), "q", PR.t("当前段")],
    ["en", PR.t("展开这段英文"), "y", PR.t("当前段"), "en"], ["edit", PR.t("改译文"), "e", PR.t("当前段"), "edit"],
    ["whiteboardInsert", PR.t("插入到白板"), "v", PR.t("当前段"), "whiteboard"],
    ["redo", PR.t("让模型重译这段"), "", PR.t("当前段"), "retranslate"],
    ["page", PR.t("看这段的原页"), "p", PR.t("当前段"), "pages"], ["copy", PR.t("复制这段译文"), "c", PR.t("当前段")],
  ];
  const DEF_KEYS = Object.fromEntries(PR.KEY_ACTIONS.map(([id, , k]) => [id, k]));
  const DEF_FEATURES = Object.fromEntries(PR.FEATURES.map(([id, , on]) => [id, on]));
  const avoidInkKeyConflicts = keys => {
    for (const id of ["whiteboardInsert", "inkToggle", "inkEraser", "stickerToggle"]) {
      if (keys[id] && Object.entries(keys).some(([other, key]) => other !== id && key === keys[id])) keys[id] = "";
    }
    return keys;
  };

  const ui = PR.ls.get("easyread-ui", {});
  PR.features = Object.assign({}, DEF_FEATURES, ui.features || {});
  PR.keysOn = ui.keys_on !== false;
  PR.keymap = avoidInkKeyConflicts(Object.assign({}, DEF_KEYS, PR.ls.get("easyread-keys", {})));

  PR.feature = (id) => PR.features[id] !== false && !(id === "pages" && PR.pwa?.offline);
  const show = (k) => (!k ? "" : k === " " ? PR.t("空格") : k.length === 1 ? k.toUpperCase() : k);
  PR.keyName = show;
  PR.keyOf = (id) => (PR.keysOn ? show(PR.keymap[id]) : "");
  PR.keyAction = function (k) {
    if (!PR.keysOn) return null;
    if (k === "+") k = "=";
    if (k === "_") k = "-";
    const a = PR.KEY_ACTIONS.find(([id, , , , need]) => PR.keymap[id] === k && (!need || PR.feature(need)));
    return a ? a[0] : null;
  };

  /* 设置页保存时调用：{features, keys_on, keys} */
  PR.applyUi = function (next, persist) {
    if (next.features) PR.features = Object.assign({}, DEF_FEATURES, next.features);
    if (next.keys_on != null) PR.keysOn = !!next.keys_on;
    if (next.keys) PR.keymap = avoidInkKeyConflicts(Object.assign({}, DEF_KEYS, next.keys));
    const diff = Object.fromEntries(Object.entries(PR.keymap).filter(([id, k]) => DEF_KEYS[id] !== k));
    PR.ls.set("easyread-ui", { features: PR.features, keys_on: PR.keysOn });
    PR.ls.set("easyread-keys", diff);
    if (persist) {
      PR.savePrefs("ui", { features: PR.features, keys_on: PR.keysOn });
      PR.savePrefs("keys", Object.assign(Object.fromEntries(Object.keys(DEF_KEYS).map((id) => [id, null])), diff));
    }
    PR.emit && PR.emit("ui-changed");
  };
  PR.defaultKeys = () => Object.assign({}, DEF_KEYS);

  // Sibling frames/tabs receive changes without echoing storage writes or POSTs.
  window.addEventListener?.("storage", event => {
    if (event.key !== "easyread-ui" && event.key !== null) return;
    try {
      const next = event.key === null ? {} : JSON.parse(event.newValue || "{}");
      if (!next || typeof next !== "object" || Array.isArray(next)) return;
      const features = Object.assign({}, DEF_FEATURES, next.features || {});
      if (JSON.stringify(features) === JSON.stringify(PR.features) && (next.keys_on !== false) === PR.keysOn) return;
      PR.features = features; PR.keysOn = next.keys_on !== false;
      PR.emit && PR.emit("ui-changed");
    } catch (_) { /* Ignore a malformed preference cache. */ }
  });

  /* 服务端 prefs 到了之后以它为准 */
  PR.useServerUi = function (p) {
    const cached = PR.ls.get("easyread-ui", {});
    // A slow initial prefs read must not overwrite a newer local/tab preference.
    const ui = p._uiAtLoad !== undefined && p._uiAtLoad !== JSON.stringify(cached) ? cached : p.ui || {};
    const keys = p.keys ? Object.fromEntries(Object.entries(p.keys).filter(([, v]) => v !== null)) : null;
    PR.applyUi({ features: ui.features || PR.features, keys_on: ui.keys_on, keys: keys ? Object.assign({}, DEF_KEYS, keys) : PR.keymap }, false);
    PR.emit && PR.emit("server-ui-ready");
  };
})(window.PR);
