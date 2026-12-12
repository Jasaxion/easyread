/* A hidden terminal is still the native session's writer. Never detach it to change views. */
(function (PR, W) {
  "use strict";
  const T = W.sessionTerminal = {}, frames = new Map(), opening = new Set();
  const owns = id => frames.has(id) || opening.has(id);
  const engineSupportsTerminal = (S, session) => {
    if (!session) return true;
    const engine = S.engines?.find?.(item => item.id === session.engine);
    if (engine?.capabilities?.terminal === false) return false;
    const perSession = session.capabilities?.terminal ?? S.capabilities?.engines?.[session.engine]?.terminal;
    return perSession !== false;
  };
  T.owns = owns;
  T.url = value => {
    const url = new URL(value, location.href);
    if (url.origin !== location.origin || !["http:", "https:"].includes(url.protocol) ||
      url.username || url.password || url.search || url.hash || !/^\/workspace-terminal\/[a-zA-Z0-9_-]+\/$/.test(url.pathname)) {
      throw new Error(PR.t("终端地址无效"));
    }
    return url.href;
  };
  T.dispose = id => {
    const entry = frames.get(id);
    entry?.releaseTheme(); entry?.releaseTouch(); entry?.frame.remove(); frames.delete(id);
  };
  T.observe = session => {
    if (session && !session.terminal_open && !opening.has(session.id)) T.dispose(session.id);
  };
  T.reconcile = sessions => {
    const active = new Set(sessions.filter(session => session.terminal_open).map(session => session.id));
    for (const id of frames.keys()) if (!active.has(id) && !opening.has(id)) T.dispose(id);
  };
  T.toggle = async () => {
    const S = W.sessions, session = S.current, id = session?.id;
    if (!id || S.isPending(id)) return;
    const entry = frames.get(id);
    if (entry) { entry.visible = !entry.visible; S.render(); if (entry.visible) W.focusWorkspaceCompanion?.(); return; }
    // Reopening an existing terminal is allowed, but must never cancel GUI work.
    if (!session.terminal_open && (!engineSupportsTerminal(S, session) || S.loadError || session.native_sync_warning || W.sessionOwnsWork(session))) return;
    opening.add(id); S.render();
    try {
      const data = await S.mutate(id, "terminal", {}), url = T.url(data.url);
      const frame = PR.el("iframe", { src: url, title: PR.t("原生 CLI 终端"), class: "ws-terminal-frame" });
      // A late response belongs to its original session, never the newly selected pane.
      const visible = S.current?.id === id;
      frame.hidden = !visible; W.$("ws-terminal-frames").append(frame);
      frames.set(id, { frame, visible, releaseTheme: PR.terminalTheme.register(frame), releaseTouch: PR.terminalTouch.register(frame) });
    } finally { opening.delete(id); S.render(); }
    if (frames.get(id)?.visible && S.current?.id === id) W.focusWorkspaceCompanion?.();
    await S.poll();
  };
  T.stop = async () => {
    const S = W.sessions, id = S.current?.id;
    if (!id || S.isPending(id) || !(owns(id) || S.current.terminal_open)) return;
    if (!await PR.confirm({ title: PR.t("停止并关闭原生终端？"),
      body: PR.t("这会终止此终端及其中正在执行的任务，保留会话历史。仅切回图形界面不会停止终端。"),
      danger: true, ok: PR.t("停止并关闭终端") })) return;
    if (S.current?.id !== id || S.isPending(id) || !(owns(id) || S.current.terminal_open)) return;
    const data = await S.mutate(id, "cancel", {});
    if (data.session?.terminal_open) throw new Error(PR.t("终端仍在运行，请核对状态后重试停止。"));
    T.dispose(id); S.render();
  };
  T.init = () => {
    W.$("ws-terminal").onclick = W.run(T.toggle);
    W.$("ws-terminal-stop").onclick = W.run(T.stop);
  };
  T.render = () => {
    const S = W.sessions, session = S.current, id = session?.id;
    const entry = frames.get(id), visible = !!entry?.visible, active = owns(id) || !!session?.terminal_open;
    const pending = S.isPending(id) || opening.has(id);
    for (const [sid, item] of frames) item.frame.hidden = sid !== id || !visible;
    W.$("ws-chat-label").textContent = visible ? PR.t("终端") : PR.t("问 AI");
    W.$("ws-terminal-frames").hidden = !visible;
    W.$("ws-session-gui").hidden = visible;
    const button = W.$("ws-terminal"), engineSupported = engineSupportsTerminal(S, session);
    const available = W.capabilities.terminal?.available && engineSupported;
    W.setIcon("ws-terminal", visible ? "back" : "log", visible ? PR.t("返回图形界面") : PR.t("显示原生终端"));
    button.setAttribute("aria-pressed", String(visible));
    button.disabled = !id || pending || (!entry && (!available || (!active && (!!S.loadError || !!session?.native_sync_warning || W.sessionOwnsWork(session)))));
    const note = W.$("ws-terminal-note");
    note.textContent = active && !visible ? PR.t("终端运行中，停止后可继续问答。") : "";
    if (!engineSupported) button.title = PR.t("Antigravity CLI 工作区会话暂不支持内嵌原生终端同步，请使用图形界面对话或设置页终端");
    else if (!W.capabilities.terminal?.available) button.title = W.capabilities.terminal?.reason || PR.t("原生终端需要服务器安装 ttyd；聊天仍可使用完整 Agent 工具。");
    note.hidden = !note.textContent;
    W.setIcon("ws-terminal-stop", "stop", PR.t("停止并关闭终端"));
    W.$("ws-terminal-stop").hidden = !active;
    W.$("ws-terminal-stop").disabled = pending;
  };
})(window.PR, window.PR.workspaces);
