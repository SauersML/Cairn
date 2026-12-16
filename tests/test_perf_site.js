// The generated page's shortcuts against the plain way of doing the same thing.
// Run: node tests/test_perf_site.js cairn.py
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(process.argv[2], 'utf8');
function cut(start, end) {
  const i = source.indexOf(start), j = source.indexOf(end, i);
  assert(i >= 0 && j > i, start);
  return source.slice(i, j);
}
let seed = 7;
const random = n => (seed = (seed * 1103515245 + 12345) % 2147483648) % n;
const pick = (list, n) => Array.from({length:n}, () => list[random(list.length)]);
const plain = value => JSON.parse(JSON.stringify(value));

function graph(size) {
  const ids = Array.from({length:size}, (_, i) => 'c' + i);
  const claims = ids.map(id => ({id, title:'claim ' + id, depth:0,
    status:['OPEN','ESTABLISHED'][random(2)],
    refuters:random(6) ? undefined : pick(ids, 1),
    kills:random(4) ? undefined : pick(Array.from({length:size}, (_, i) => 'r' + i), 1)}));
  const routes = Array.from({length:size}, (_, i) => ({id:'r' + i, title:'route r' + i,
    target:random(size), requires:pick([...ids.keys()], random(4)), status:random(5) ? 'ACTIVE' : 'INVALIDATED'}));
  return {claims, routes, shards:4, texts:0};
}
function page(data) {
  const context = vm.createContext({GIVEN:plain(data)});
  vm.runInContext(cut('function unpack(d){', 'const DATA=') + 'const DATA=unpack(GIVEN);', context);
  return code => vm.runInContext(code, context);
}

test('the page derives relations and drawings from the routes', () => {
  const run = page({claims:[{id:'a', title:'A'}, {id:'b', title:'B', kills:['r2']}, {id:'c', title:'C'}],
    routes:[{id:'r0', title:'t', target:0, requires:[1, 2], status:'ACTIVE', blocked:[2]},
      {id:'r1', title:'t', target:0, requires:[1], status:'ACTIVE'},
      {id:'r2', title:'t', target:2, requires:[], status:'INVALIDATED', killers:['b']},
      {id:'r3', title:'t', target:1, requires:[], status:'COMPLETE'}]});
  assert.deepEqual(plain(run('DATA.claims.map(c=>[c.into,c.needs,c.kills,c.impact])')),
    [[['r0', 'r1'], [], [], 0], [['r3'], ['r0', 'r1'], ['r2'], 0], [['r2'], ['r0'], [], 0]]);
  assert.deepEqual(plain(run('[DATA.junctions,DATA.links,DATA.dead].map(x=>x.map(y=>y.route))')),
    [['r0'], ['r1'], ['r2']]);
  assert.deepEqual(plain(run('DATA.routes.r0')), {title:'t', target:'a', requires:['b', 'c'],
    dead:false, killers:[], status:'ACTIVE', blocked:['c']});
});

test('statement shards are found by CRC-32', () => {
  const run = page(graph(1));
  run(cut('function shardOf(id,count){', 'function detailFor(id){'));
  assert.equal(run("shardOf('123456789',4294967296)"), 0xCBF43926);
  assert.equal(run("shardOf('some-node-id',2048)"), run("shardOf('some-node-id',4096)") % 2048);
});

test('counterfactuals agree with firing every route until nothing changes', () => {
  function naive(DATA, id) {
    const routes = Object.entries(DATA.routes), same = (a, b) => a.size === b.size && [...a].every(x => b.has(x));
    let prevInv = new Set(), prevRef = new Set();
    const seen = new Set(['|']);
    for (let step = 0; step < 64; step++) {
      const est = new Set(prevRef.has(id) ? [] : [id]);
      for (let changed = true; changed;) {
        changed = false;
        for (const [rid, r] of routes)
          if (!prevInv.has(rid) && !prevRef.has(r.target) && !est.has(r.target)
              && r.requires.every(q => est.has(q))) { est.add(r.target); changed = true; }
      }
      const ref = new Set(DATA.claims.filter(c => c.refuters.some(q => est.has(q))).map(c => c.id));
      const inv = new Set(DATA.claims.filter(c => est.has(c.id)).flatMap(c => c.kills));
      for (const [rid, r] of routes) if (ref.has(r.target) || r.requires.some(q => ref.has(q))) inv.add(rid);
      if (same(inv, prevInv) && same(ref, prevRef)) return [[...est].sort(), [...inv].sort(), true];
      const key = [...inv].sort().join() + '|' + [...ref].sort().join();
      if (seen.has(key)) return [[...est].sort(), [...inv].sort(), false];
      seen.add(key); prevInv = inv; prevRef = ref;
    }
    return [[], [], false];
  }
  for (let round = 0; round < 25; round++) {
    const run = page(graph(2 + random(14)));
    run(cut('const RT=id=>', 'function givesFor(id){'));
    const DATA = run('DATA');
    for (const c of DATA.claims)
      assert.deepEqual(plain(run(`(x=>[[...x.est].sort(),[...x.inv].sort(),x.stable])(counterfactual('${c.id}'))`)),
        naive(DATA, c.id));
  }
});

test('focus agrees with reading every edge', () => {
  for (let round = 0; round < 40; round++) {
    const nodes = Array.from({length:8}, (_, i) => ({id:'n' + i, type:i % 3 ? 'claim' : 'junction', route:i % 3 ? undefined : 'r' + i}));
    const REAL = Array.from({length:14}, () => ({source:nodes[random(8)], target:nodes[random(8)], route:random(4) ? 'r' + random(6) : null}));
    const context = vm.createContext({REAL});
    vm.runInContext(cut('const _ends=', 'function highlight(d){'), context);
    for (const d of nodes) {
      const at = l => l.source === d || l.target === d;
      const routes = new Set(d.type === 'claim' ? REAL.filter(l => at(l) && l.route).map(l => l.route) : [d.route]);
      const edges = REAL.filter(l => at(l) || l.route && routes.has(l.route));
      context.d = d;
      const got = vm.runInContext('focusSet(d)', context);
      assert.deepEqual(new Set(got.edges), new Set(edges));
      assert.deepEqual([...got.keep].sort(), [...new Set([d.id, ...edges.flatMap(l => [l.source.id, l.target.id])])].sort());
    }
  }
});

async function search(data, texts, queries) {
  const elements = {}, fetched = [];
  const element = id => elements[id] ||= {value:'', innerHTML:'', textContent:'', children:[], on:{},
    classList:{add() {}, remove() {}}, focus() {}, blur() {}, addEventListener(kind, fn) { this.on[kind] = fn; }};
  const context = vm.createContext({GIVEN:plain(data), setTimeout, Date, Intl, location:{hash:''},
    document:{getElementById:element, addEventListener() {}},
    fetch:async path => { fetched.push(path); const rows = texts[+path.match(/search-(\d+)/)[1]];
      return {ok:!!rows, json:async () => rows}; }});
  vm.runInContext(cut('function unpack(d){', 'const DATA=') + 'const DATA=unpack(GIVEN);'
    + cut('const ESC=', 'let panelLoad') + cut('(function(){\nvar $=', '"""'), context);
  const answers = [];
  for (const query of queries) {
    element('palq').value = query;
    element('palq').on.input();
    for (let i = 0; i < 500 && /eading/.test(element('palcount').textContent + element('palhits').innerHTML); i++)
      await new Promise(done => setTimeout(done, 2));
    answers.push([...element('palhits').innerHTML.matchAll(/class="sub">(.*?)<\/span>/g)].map(m => m[1].replace(/<[^>]*>/g, '')));
  }
  return {answers, fetched, count:element('palcount').textContent, html:element('palhits').innerHTML};
}
const corpus = {claims:Array.from({length:60}, (_, i) => ({id:'claim-' + i, title:'title ' + i, status:'OPEN'})),
  routes:[], shards:32, texts:3};
test('search reads statements only when ids and titles leave room', async () => {
  const texts = [{'claim-3':'the Needle is here'}, {'claim-4':'needle'}, {'claim-5':'here a needle'}];
  const wide = await search(corpus, texts, ['title']);
  assert.equal(wide.fetched.length, 0);
  assert.equal(wide.count, '40+ results');
  const deep = await search(corpus, texts, ['needle', 'needle here', 'claim-7']);
  assert.deepEqual(deep.answers, [['claim-4', 'claim-3', 'claim-5'], ['claim-3', 'claim-5'], ['claim-7']]);
  assert.equal(deep.fetched.length, 3);
});
test('search still answers from titles when statements cannot be read', async () => {
  const none = await search(corpus, [], ['title 59', 'needle']);
  assert.deepEqual(none.answers, [['claim-59'], []]);
  assert.equal(none.count, '0 results');
});
