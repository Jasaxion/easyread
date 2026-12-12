/* Claude Code 模型下拉框 / Codex、Pi 可输入的模型建议，翻译和问 AI 共用（API 的表单在 settings-api.js）。
   名单来自 /api/engines 的 models（后端 cli_models.py）：Codex 优先使用自定义目录，未配置时读 CLI 缓存；Claude 的别名带上实际版本。
   Grok Build / Antigravity / Cursor / CodeBuddy CLI 没有现成的模型名单，模型名自己填，空着用 CLI 自己的默认。 */
(function (PR) {
  "use strict";
  /* efforts：能传的推理强度（和后端 agent_cli.SPECS 一致），空的就不显示推理强度 */
  PR.agentClis = {
    pi: { name: "Pi Agent", efforts: ["off", "minimal", "low", "medium", "high", "xhigh", "max"] },
    qoder: { name: "Qoder CN CLI", efforts: [] },
    opencode: { name: "OpenCode CLI", efforts: [] },
    zcode: { name: "ZCode CLI", efforts: [], defaultOnly: true },
    grok: { name: "Grok Build", efforts: ["low", "medium", "high"] },
    agy: { name: "Antigravity CLI", efforts: ["low", "medium", "high", "xhigh", "max"] },
    cursor: { name: "Cursor CLI", efforts: [] },
    codebuddy: { name: "CodeBuddy CLI", efforts: [] },
  };
  PR.isAgentCli = (k) => Object.prototype.hasOwnProperty.call(PR.agentClis, k);
  PR.isCli = (k) => k === "claude" || k === "codex" || PR.isAgentCli(k);
  PR.cliName = (k) => (k === "claude" ? "Claude Code" : k === "codex" ? "Codex CLI" : PR.isAgentCli(k) ? PR.agentClis[k].name : k);
  const FALLBACK = { claude: { models: [{ id: "opus", name: "Opus", desc: PR.t("最强") }, { id: "sonnet", name: "Sonnet", desc: PR.t("快、省") }, { id: "haiku", name: "Haiku", desc: PR.t("最快最省") }] },
    codex: { default: "", models: [] }, agy: { default: "", models: [] }, pi: { default: "", models: [] } };
  const lists = (s) => (s.models || FALLBACK);

  PR.modelDefault = (s, engine) => {
    const catalog = lists(s)[engine];
    if (!catalog || !catalog.default) return "";
    const match = (catalog.models || []).find(m => m.id === catalog.default);
    return match?.actual || match?.name || catalog.default;
  };
  PR.modelDefaultLabelText = (s, engine) => {
    const name = PR.modelDefault(s, engine);
    if (name) return PR.t("跟随默认（{model}）", {model: name});
    const last = lists(s)[engine]?.last_used;
    return last ? PR.t("CLI 默认（上次使用 {model}）", {model: last}) : PR.t("跟随 CLI 默认（型号未确认）");
  };

  PR.cliModelOptions = function (s, engine, value) {
    const L = lists(s)[engine] || FALLBACK[engine];
    let opts;
    if (engine === "claude") {
      opts = L.models.map((m) => [m.id, m.actual || PR.t("{name}（版本未确认）", {name: "Claude " + m.name})]);
    } else {
      opts = L.models.map((m) => [m.id, m.name || m.id]);
      const saved = [...(s.chat?.models || []).filter(m => m.engine === engine).map(m => m.model), s.cfg?.[engine]?.model];
      for (const id of saved) {
        if (id && !opts.some(([v]) => v === id)) opts.push([id, id]);
      }
    }
    opts.unshift(["", PR.modelDefaultLabelText(s, engine)]);
    if (value && !opts.some(([v]) => v === value)) opts.push([value, value]);
    return opts;
  };
  let cliListId = 0;
  PR.cliModelSelect = (s, engine, value, attrs) => {
    const options = PR.cliModelOptions(s, engine, value);
    if (!["codex", "agy", "pi"].includes(engine)) return '<select class="input" ' + attrs + '>' + PR.opt(options, value) + '</select>';
    const id = engine + "-models-" + (++cliListId);
    const sources = {config: "config.toml", model_catalog_json: "model_catalog_json", models_cache: "models_cache.json"};
    const statuses = {missing: PR.t("缺失"), unreadable: PR.t("无法读取"), invalid: PR.t("格式无效"),
      empty: PR.t("名单为空"), filtered_empty: PR.t("无可显示的模型")};
    const diagnostics = (engine === "codex" ? lists(s).codex?.diagnostics || [] : []).filter(d => sources[d.source] && statuses[d.status])
      .map(d => sources[d.source] + " · " + statuses[d.status]).join("; ");
    return '<input class="input" type="text" ' + attrs + ' value="' + PR.esc(value || "") + '" list="' + id +
      '" aria-describedby="' + id + '-hint" placeholder="' + PR.esc(PR.modelDefaultLabelText(s, engine)) + '" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">' +
      '<datalist id="' + id + '">' + PR.opt(options.filter(([v]) => v), null) + '</datalist>' +
      '<small class="hint" id="' + id + '-hint">' + PR.esc(engine === "pi" ? PR.t("可输入 provider/id；留空跟随 Pi 默认。仅显示 CLI 返回或已配置的型号，不保证账号可用。") : PR.t("可输入模型 ID；留空跟随 CLI 默认。建议来自本地文件或已配置模型，未经服务商验证。")) +
      (diagnostics ? '<br>' + PR.esc(diagnostics) : "") + '</small>';
  };
  PR.piInstallHelp = () => '<div class="cli-install-help"><p class="hint">' + PR.t("Pi Agent 需要 Node.js ≥ 22.19。安装或更新到 npm 最新版：") +
    '</p><code>npm install -g --ignore-scripts @earendil-works/pi-coding-agent@latest</code><p class="hint">' +
    PR.t("登录操作会启动 pi；请在终端输入 /login。登录状态只检查默认提供商，不刷新凭据；版本号不代表已登录。") + '</p></div>';
  PR.piCommandField = s => '<label class="field"><span>' + PR.t("Pi 命令（所有 Pi 模型共用）") + '</span><input class="input" data-k="pi.command" value="' + PR.esc(s.cfg.pi?.command || '') + '" placeholder="pi" autocomplete="off" spellcheck="false"></label>';
  PR.agyInstallHelp = () => '<div class="cli-install-help"><p class="hint">' + PR.t("安装官方 Antigravity CLI（Linux/macOS）：") +
    '</p><code>curl -fsSL https://antigravity.google/cli/install.sh | bash</code><p class="hint">' +
    PR.t("登录会运行 agy login --no-browser，请在浏览器打开链接并粘贴授权码；登录状态运行 agy login --status；版本号不代表已登录。") + '</p></div>';
  PR.agyCommandField = s => '<label class="field"><span>' + PR.t("Antigravity 命令（所有 Antigravity 模型共用）") + '</span><input class="input" data-k="agy.command" value="' + PR.esc(s.cfg.agy?.command || '') + '" placeholder="agy" autocomplete="off" spellcheck="false"></label>';
  PR.modelDefaultLabel = function (s, f, key) {
    if (PR.isAgentCli(f.kind) && !["pi", "agy"].includes(f.kind)) return PR.t("跟随默认");
    const L = lists(s)[f.kind] || {};
    const model = (L.models || []).find((m) => m.id === (f.model || L.default));
    const value = key === "reasoning_effort"
      ? L.configured_reasoning || (model && model.default_reasoning) || ""
      : L.configured_tier === "fast" ? PR.t("开启 Fast")
      : L.configured_tier === "default" || (f.kind === "codex" && !L.configured_tier) ? PR.t("标准速度") : "";
    return value ? PR.t("跟随默认（{model}）", { model: value }) : PR.t("使用默认设置");
  };

  PR.modelReasoningFields = function (s, f) {
    if (PR.isAgentCli(f.kind)) {
      const levels = PR.agentClis[f.kind].efforts;
      return levels.length ? '<div class="grid2"><label class="field"><span>' + PR.t("推理强度") + '</span><select class="input" data-reasoning="reasoning_effort">' +
        PR.opt([["", PR.modelDefaultLabel(s, f, "reasoning_effort")], ...levels.map((v) => [v, v])], f.reasoning_effort || "") + "</select></label></div>" : "";
    }
    const L = lists(s)[f.kind] || {};
    const model = (L.models || []).find((m) => m.id === (f.model || L.default));
    let levels = ["none", "minimal", "low", "medium", "high", "xhigh", "max"];
    if (f.kind === "codex") levels = model && model.reasoning_levels && model.reasoning_levels.length ? model.reasoning_levels : ["low", "medium", "high", "xhigh", "max"];
    if (f.kind === "claude") levels = /haiku/i.test(f.model) ? [] : ["low", "medium", "high", "xhigh", "max"];
    const opts = [["", PR.modelDefaultLabel(s, f, "reasoning_effort")], ...levels.map((v) => [v, v])];
    if (f.reasoning_effort && !levels.includes(f.reasoning_effort)) opts.push([f.reasoning_effort, f.reasoning_effort]);
    const field = (key, label, options) => '<label class="field"><span>' + label + '</span><select class="input" data-reasoning="' + key + '">' + PR.opt(options, f[key] || "") + '</select></label>';
    return '<div class="grid2"' + (f.kind === "codex" ? ' data-codex-reasoning' : '') + '>' + field("reasoning_effort", PR.t("推理强度"), opts) +
      (f.kind === "claude" ? "" : field("service_tier", "Fast", [["", PR.modelDefaultLabel(s, f, "service_tier")], ["fast", PR.t("开启 Fast")], ["default", PR.t("标准速度")]])) + '</div>';

  };

})(window.PR);
