const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, 'easyread/web', file), 'utf8');
test('browser library exposes research/workspaces and tabs-mode integration alongside current resources', () => {
  const html = read('library.html');
  for (const feature of ['href="/research"', 'href="/workspaces"', 'common/tabs-mode.js', 'id="libraryAskBtn"', 'library-search.js', 'pdf-export.js', 'settings-cloud.js', 'settings-custom-apis.js', 'translation-task.js']) assert.ok(html.includes(feature), feature);
  assert.ok(html.indexOf('common/markup.js') < html.indexOf('library/app.js'));
  assert.ok(html.indexOf('common/util.js') < html.indexOf('common/research-task-monitor.js'));
  assert.match(read('css/library.css'), /\.library-workspaces[^}]*display: flex/);
  const libCss = read('css/library.css');
  assert.match(libCss, /body:has\(>\s*\.lib\)\s*>\s*\.topbar\s*\{[^}]*position:\s*relative;/s);
  assert.match(libCss, /body:has\(>\s*\.lib\)\s*>\s*\.lib\s*\{[^}]*padding-top:\s*0;/s);
  assert.match(libCss, /\.detail-inner\s*\{[^}]*width:\s*min\(400px,\s*100%\)/s);
  assert.match(libCss, /\.lib\.has-detail\s+\.detail\s*\{[^}]*position:\s*absolute;[^}]*top:\s*0;[^}]*bottom:\s*0;/s);
  assert.match(read('css/categories.css'), /\.side\.side-open\s*\{[^}]*position:\s*absolute;[^}]*inset:\s*0\s+auto\s+0\s+0;/s);
  assert.match(read('js/library/app.js'), /ResizeObserver/);
});
test('research and shell entrypoints load real resources in dependency order and keep EasyRead branding', () => {
  for (const file of ['library.html', 'research.html', 'tabs.html']) {
    const html = read(file);
    for (const match of html.matchAll(/(?:src|href)="(\/web\/[^"?#]+)"/g)) {
      assert.ok(fs.existsSync(path.join(root, 'easyread', match[1])), `${file}: ${match[1]}`);
    }
    assert.ok(!html.includes('PaperRead'));
    assert.ok(!html.includes('paperread-mark.png'));
  }
  const research = read('research.html'), tabs = read('tabs.html');
  for (const view of ['board','explore','candidates','summaries','retrieval','comparisons','keywords','progress','path']) assert.ok(research.includes(`data-view="${view}"`));
  for (const dependency of ['common/desktop-bridge.js','common/confirm.js','common/pick-folder.js','common/markup.js','research/progress.js','research/retrieval.js','research/path-map.js','common/research-task-monitor.js']) assert.ok(research.indexOf(dependency) < research.indexOf('research/workspace.js'));
  assert.ok(tabs.indexOf('common/tabs-session.js') < tabs.indexOf('js/tabs.js'));
});
