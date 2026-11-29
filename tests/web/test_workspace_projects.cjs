const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const flush = () => new Promise(resolve => setImmediate(resolve));
function fixture(project = null) {
  const nodes = new Map(), documentEvents = new Map(), windowEvents = new Map(), reads = [], visits = [], warnings = [];
  let visible = true, fail = false;
  function el(tag, attrs = {}) {
    return Object.assign({tag, children: [], value: '', isConnected: true, classList: {add() {}},
      append(...items) { this.children.push(...items); }, replaceChildren(...items) { this.children = items; }, addEventListener() {}}, attrs);
  }
  const W = {base:'/api/workspaces',project,isVisible:()=>visible,
    $:id=>{if(!nodes.has(id))nodes.set(id,el('div'));return nodes.get(id);},
    servers:{label:()=>'',init(){}},iconButton:()=>el('button'),empty:s=>el('div',{text:s}),button:()=>el('button'),error:e=>warnings.push(e),
    data:{projects:[],library_id:'test-library',token:'test-token'},request:async url=>{reads.push(url);return W.data;}};
  const PR = {workspaces:W,token:'test-token',el,icon:()=>'',relTime:s=>s,toast:s=>warnings.push(s),
    t:(s,args)=>args?s.replace(/\{(\w+)\}/g,(_,key)=>args[key]):s};
  class Clock extends Date { static now() { return Date.parse('2026-01-20T00:00:00Z'); } }
  const listen = events => (type, callback) => { if(!events.has(type))events.set(type,[]);events.get(type).push(callback); };
  const fire = (events,type,event={}) => { for(const callback of events.get(type)||[])callback(event); };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../../easyread/web/js/workspaces/projects.js'),'utf8'),{
    window:{PR,addEventListener:listen(windowEvents)},document:{addEventListener:listen(documentEvents)},Date:Clock,URLSearchParams,
    fetch:async(url,options)=>{visits.push({url,options});if(fail)throw new Error('offline');return {ok:true,json:async()=>({last_opened:'2026-01-20T00:00:00Z'})};}
  });
  return {W,PR,reads,visits,warnings,setFail:v=>{fail=v;},setVisible:v=>{visible=v;},
    documentEvent:type=>fire(documentEvents,type),windowEvent:(type,event)=>fire(windowEvents,type,event)};
}
const all = node => [node, ...node.children.flatMap(all)];

test('old edited projects are grouped by visits, with creation fallback and explicit labels', async()=>{
  const {W}=fixture();
  W.data.projects=[
    {id:'recent',name:'Recently opened',created:'2025-01-01Z',updated:'2025-01-01Z',last_opened:'2026-01-19T00:00:00Z'},
    {id:'old',name:'Not recently opened',created:'2025-01-01Z',updated:'2026-01-20T00:00:00Z',last_opened:'2026-01-01T00:00:00Z'},
    {id:'legacy',name:'Legacy',created:'2025-01-01T00:00:00Z',updated:'2026-01-20T00:00:00Z'}];
  await W.projects.refresh();
  const list=W.$('ws-project-list'),older=list.children.find(x=>x.tag==='details');
  assert.equal(older.open,false);
  assert.equal(older.children[0].text,'7 天前的项目 · 2');
  assert.ok(all(list.children[0]).some(x=>x.text==='最近打开于 2026-01-19T00:00:00Z'));
  assert.ok(all(older).some(x=>x.text==='创建于 2025-01-01T00:00:00Z'));
});

test('loaded project visits dedupe visibility events and survive Back without polling writes', async()=>{
  const f=fixture({id:'remote-project',remote:{server_id:'host'}}),{W,visits}=f;
  W.projects.watchVisits();W.projects.watchVisits();await flush();
  assert.equal(visits.length,1);assert.equal(visits[0].url,'/api/workspaces/remote-project/opened');
  assert.equal(visits[0].options.keepalive,true);assert.equal(visits[0].options.body,'{}');
  assert.equal(visits[0].options.headers['X-Token'],'test-token');
  for(let i=0;i<3;i++) { f.documentEvent('visibilitychange');f.documentEvent('easyread:visibility'); }
  await flush();assert.equal(visits.length,1);
  f.setVisible(false);f.documentEvent('easyread:visibility');
  f.setVisible(true);f.documentEvent('easyread:visibility');f.documentEvent('visibilitychange');await flush();
  assert.equal(visits.length,2);
  f.windowEvent('pagehide');f.windowEvent('pageshow',{persisted:true});await flush();assert.equal(visits.length,3);
  assert.equal(W.project.last_opened,'2026-01-20T00:00:00Z');
});

test('hidden preload waits for entry; visit failures are advisory and returning home refreshes the list', async()=>{
  const project=fixture({id:'p'});project.setVisible(false);project.W.projects.watchVisits();await flush();
  assert.equal(project.visits.length,0);
  project.setFail(true);project.setVisible(true);project.documentEvent('visibilitychange');await flush();
  assert.equal(project.visits.length,1);assert.equal(project.warnings.length,1);assert.equal(project.W.project.id,'p');
  assert.equal(project.W.project.last_opened,undefined);
  project.documentEvent('easyread:visibility');await flush();assert.equal(project.visits.length,1,'no automatic retry');
  const home=fixture();await home.W.projects.refresh();home.W.projects.watchVisits();assert.equal(home.reads.length,1);
  home.setVisible(false);home.documentEvent('easyread:visibility');
  home.setVisible(true);home.documentEvent('easyread:visibility');home.documentEvent('visibilitychange');await flush();
  assert.equal(home.reads.length,2);assert.equal(home.visits.length,0);
});
