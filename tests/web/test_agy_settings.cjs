const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

function fixture(installed = true) {
  const dialog = { addEventListener() {} };
  const model = { id: 'cmModel', value: '', tagName: 'INPUT', dataset: {}, matches: () => false };
  const effort = { value: '' };
  const command = { dataset: { k: 'agy.command' }, value: '/usr/local/bin/agy', matches: () => false };
  const PR = {
    settingsTabs: {},
    t: (s, v = {}) => s.replace(/\{(\w+)\}/g, (_, k) => v[k]),
    esc: s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;'),
    icon: () => '',
    $: selector => ({ '#settingsDlg': dialog, '#cmModel': model, '[data-reasoning="reasoning_effort"]': effort }[selector] || null),
    $$: selector => selector === '[data-k]' ? [command] : [],
    customApis: { find: () => null },
    settingsRender() {},
  };
  const context = { window: { PR, addEventListener() {} }, document: { addEventListener() {} }, location: { search: '' }, URLSearchParams };
  for (const name of ['settings.js', 'settings-models.js', 'settings-translation.js', 'settings-chat.js']) {
    vm.runInNewContext(fs.readFileSync('easyread/web/js/common/' + name, 'utf8'), context);
  }
  const state = {
    cfg: { engine: 'claude', claude: {}, codex: {}, openai: {}, pi: { command: 'pi', model: '' }, agy: { command: '', model: '' } },
    chat: { models: [], default: '' },
    presets: [],
    transChecked: true,
    sources: [{ id: 'agy', name: 'Antigravity CLI', installed }],
    models: { agy: { models: [{ id: 'gemini-4-carbon', name: 'Gemini 4 Carbon' }], default: '' } },
  };
  PR.settingsRender = () => {};
  PR.saveModelSettings = () => { state.saved = JSON.parse(JSON.stringify({ cfg: PR.settingsTabs.engine.collect(state), chat: state.chat })); };
  const click = (action, i = '0') => PR.settingsTabs.chat.click({
    target: { closest: selector => selector === '[data-cm]' ? { dataset: { cm: action, i }, getAttribute: () => 'false' } : null },
  }, state);
  return { PR, state, model, effort, command, click };
}

test('Antigravity CLI model form renders datalist suggestions, agy.command field and install help without fake QA capability button', async () => {
  const { PR, state, click } = fixture(true);
  await click('add');
  const html = PR.settingsTabs.chat.render(state);
  assert.match(html, /value="agy" selected/);
  assert.match(html, /<input[^>]*id="cmModel"[^>]*list="agy-models-/);
  assert.match(html, /value="gemini-4-carbon"/);
  assert.match(html, /data-k="agy.command"/);
  assert.match(html, /antigravity\.google\/cli\/install\.sh/);
  assert.match(html, /agy login --no-browser/);
  assert.doesNotMatch(html, /data-qa-manage="agy"/);
});

test('uninstalled Antigravity CLI remains selectable as a manual source', () => {
  const { PR, state } = fixture(false);
  state.form = { kind: 'claude', model: '' };
  state.editing = 'new';
  const html = PR.settingsTabs.chat.render(state);
  assert.match(html, /value="agy">Antigravity CLI · 未检测到/);
});
