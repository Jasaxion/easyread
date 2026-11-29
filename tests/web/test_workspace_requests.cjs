const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');

test('expired Pi questions become stable folded history, not disabled reply/cancel forms', () => {
  function el(tag, props = {}) {
    return Object.assign({ tag, children: [],
      append(...items) { this.children.push(...items); items.forEach(x => { x.parent = this; }); },
      replaceChildren(...items) { this.children = []; this.append(...items); },
      remove() { this.parent.children = this.parent.children.filter(x => x !== this); },
    }, props);
  }
  const box = el('section'), W = { $: () => box, requestKey: r => JSON.stringify([r.id, r.generation]),
    button: text => el('button', { text }), input: () => el('input') };
  const context = vm.createContext({ window: { PR: { workspaces: W, t: s => s, el } } });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../../easyread/web/js/workspaces/session-requests.js'), 'utf8'), context);
  const request = {id:'question',generation:'old',kind:'pi_ui',method:'select',title:'Which direction?',options:['First','Second'],expired:true,is_blocking:true};
  W.renderSessionRequests({id:'same-session',pending_requests:[request]});
  const card = box.children[0], all = node => [node, ...node.children.flatMap(all)];
  assert.equal(card.tag, 'details'); assert.ok(!card.open);
  assert.match(card.children[0].text, /无需答复/);
  assert.ok(all(card).some(n => n.text === 'Which direction?'));
  assert.ok(all(card).some(n => n.text === 'First'));
  assert.ok(!all(card).some(n => ['form','button','select','input'].includes(n.tag)));
  card.open = true; W.renderSessionRequests({id:'same-session',pending_requests:[{...request}]});
  assert.equal(box.children[0], card, 'polling preserves expanded history');
  W.renderSessionRequests({id:'same-session',pending_requests:[{...request,generation:'new',expired:false}]});
  assert.equal(box.children[0].tag, 'form');
  assert.ok(all(box.children[0]).some(n => n.text === '提交答复'));
});
