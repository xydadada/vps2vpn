"""Frontend rendering optimization and UI polish tests (Track 2)."""
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / 'vps2vpn' / 'static'


def _read(name):
    return (STATIC / name).read_text(encoding='utf-8')


class FrontendPolishTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_request_confirmation_is_scoped_and_blocks_duplicate_decisions(self):
        app = _read('app.js')
        actions = app[app.index('function requestActions('):app.index('async function drawMembers()')]
        script = r'''
const assert = require('node:assert/strict');
const h = (tag, attrs, ...kids) => ({tag, ...attrs, kids});
const L = 'en', t = key => key === 'asked' ? ' (asked for {n} GB)' : key;
const icon = x => x, errors = [], err = e => errors.push(e);
const numOrNull = v => v === '' ? null : Number(v);
let options, answer, finish, current = true;
const modal = o => { options = o; return new Promise(resolve => { answer = resolve; }); };
const calls = [], submit = (url, body) => {
  calls.push([url, body]);
  return new Promise((resolve, reject) => { finish = {resolve, reject}; });
};
''' + actions + r'''
(async () => {
  const r = {id:7, name:'Example', reason:'Travel', add_gb:30};
  const [yes, no] = requestActions(r, () => current, submit).kids;
  const cancel = yes.onclick();
  assert.equal(options.value, '30');
  assert.equal(options.min, 0.1);
  assert.equal(options.max, 100000);
  assert.match(options.title, /30 GB/);
  assert.match(options.text, /Travel/);
  assert.equal(options.label, 'approve_gb');
  assert.equal(options.hint, 'approve_tip');
  answer(null); await cancel;
  const stale = yes.onclick(); current = false; answer('20'); await stale;
  assert.deepEqual(calls, []);
  current = true;
  const saving = yes.onclick(); answer('1.5'); await Promise.resolve();
  assert.ok(yes.disabled && no.disabled);
  await no.onclick();
  assert.deepEqual(calls, [['requests/7/approve', {add_gb:1.5}]]);
  finish.reject(Error('failed')); await saving;
  assert.equal(errors.length, 1);
  assert.ok(!yes.disabled && !no.disabled);
  const decline = no.onclick();
  assert.equal(options.maxlength, 200);
  answer('Later'); await Promise.resolve();
  assert.deepEqual(calls[1], ['requests/7/reject', {answer:'Later'}]);
  finish.resolve(); await decline;
  const original = yes.onclick();
  assert.equal(options.required, false);
  assert.equal(options.placeholder, '30');
  answer(''); await Promise.resolve();
  assert.deepEqual(calls[2], ['requests/7/approve', {add_gb:null}]);
  finish.resolve(); await original;
  process.stdout.write('done');
})().catch(e => {console.error(e); process.exit(1);});
'''
        result = subprocess.run(['node'], input=script, encoding='utf-8', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done')

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_js_files_parse_cleanly(self):
        for name in ('kit.js', 'app.js', 'member.js'):
            res = subprocess.run(['node', '--check', str(STATIC / name)],
                                 capture_output=True, text=True, timeout=15)
            self.assertEqual(res.returncode, 0, f'{name}: {res.stderr}')

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_kit_canvas_cache_livechart_throttle_and_daybars_map(self):
        kit = _read('kit.js')
        sec_canvas = kit[kit.index('function measureCanvas('):kit.index('/* Server clock estimate')]
        sec_charts = kit[kit.index('/* Server clock estimate'):kit.index('/* Progress ring')]
        script = r'''
const assert = require('node:assert/strict');
let resizeCb = null, gcrCalls = 0, rmMatch = false, mmCalls = 0, lineDashCalls = [], fillTexts = [];
const elements = [], reqFrames = [];
global.window = {
  devicePixelRatio: 2,
  matchMedia: q => { mmCalls++; return {get matches() { return q.includes('reduce') ? rmMatch : false; }}; },
  addEventListener: (ev, fn) => { if (ev === 'resize') resizeCb = fn; }
};
global.document = {
  hidden: false,
  querySelectorAll: () => elements.filter(e => e.tag === 'canvas'),
  addEventListener: () => {}
};
global.requestAnimationFrame = fn => { reqFrames.push(fn); return reqFrames.length; };
global.ResizeObserver = class {
  constructor(cb) { this.cb = cb; }
  observe(el) { this.el = el; }
  disconnect() {}
};
const noop = () => {};
const fakeCtx = {
  setTransform: noop, clearRect: noop, save: noop, restore: noop, rect: noop, clip: noop,
  beginPath: noop, closePath: noop, moveTo: noop, lineTo: noop, arc: noop, stroke: noop,
  fill: noop, quadraticCurveTo: noop, bezierCurveTo: noop,
  measureText: s => ({width: s.length * 6}),
  setLineDash: d => lineDashCalls.push(d),
  fillText: (txt, x, y) => fillTexts.push(txt), strokeText: noop,
  createLinearGradient: () => ({addColorStop: noop})
};
function mkEl(tag) {
  const el = {
    tag, children: [], classList: {add: noop, remove: noop, toggle: noop},
    append(...kids) { this.children.push(...kids); },
    addEventListener: noop, getContext: () => fakeCtx,
    getBoundingClientRect: () => { gcrCalls++; return {width: 400, height: 180}; }
  };
  elements.push(el);
  return el;
}
const h = (tag, props) => Object.assign(mkEl(tag), props || {});
const alpha = c => c;
const fmt = {mbps: v => v.toFixed(1), bytes: v => Math.round(v) + ' B'};
const KT = {now: 'now', min_ago: 'm', locale: 'en-US', no_usage: 'none', total: 'Total'};
const KT_ZH = {};
const Palette = {v: {line: '#ccc', muted: '#888', down: '#0b9e86', up: '#d4860f', text: '#111'}, mono: 'mono'};
const Ticker = {items: new Set(), add(o) { this.items.add(o); }, remove(o) { this.items.delete(o); }, start: noop, dirtyAll: noop};
const placeTip = noop;
''' + sec_canvas + '\n' + sec_charts + r'''
const cv = mkEl('canvas');
const first = setupCanvas(cv);
// the size is real numbers on the first (measured) and on later (cached) calls: a NaN size drew nothing
assert.deepEqual([first.w, first.h, cv.width, cv.height], [400, 180, 800, 360]);
const cached = setupCanvas(cv);
assert.deepEqual([cached.w, cached.h, cv.width, cv.height], [400, 180, 800, 360]);
setupCanvas(cv);
assert.equal(gcrCalls, 1, 'canvas dimensions must be cached after first measure');
resizeCb();
setupCanvas(cv);
assert.equal(gcrCalls, 2, 'window resize clears cached canvas bounds');

// LiveChart idle throttling (~20fps), cached MediaQueryList, and reduced-motion pause
let draws = 0;
const lc = new LiveChart(mkEl('div'));
lc.draw = () => { draws++; };
lc.push([{t: Clock.now() - 10, down: 1, up: 1}, {t: Clock.now() - 5, down: 2, up: 1}]);
assert.equal(lc.tick(100), true);
assert.equal(draws, 1);
assert.equal(lc.tick(116), true);   // 16ms later: skipped
assert.equal(draws, 1);
assert.equal(lc.tick(160), true);   // 60ms later: drawn
assert.equal(draws, 2);
rmMatch = true;
lc.dirty = true;
assert.equal(lc.tick(200), false);  // reduced-motion stops continuous live rAF
assert.ok(mmCalls <= 1, 'matchMedia is queried at most once instead of per frame');

// DayBars O(1) day lookup + Y-axis gridlines
const dbars = new DayBars(mkEl('div'));
dbars.set([{day: '2026-12-01', upload: 512, download: 1024}], ['2026-11-30', '2026-12-01']);
lineDashCalls = [];
fillTexts = [];
dbars.draw(1);
assert.ok(lineDashCalls.some(d => d.length === 2), 'DayBars draws dashed Y-axis gridlines');
assert.ok(fillTexts.some(t => t.endsWith(' B')), 'DayBars labels Y-axis gridlines');
'''
        res = subprocess.run(['node', '-'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_app_throttling_polling_and_users_diff_skip(self):
        app = _read('app.js')
        self.assertIn("button', {class: 'btn sm soft'", app)
        self.assertIn("class: 'mob-exp'", app)
        self.assertIn("class: 'creds masked'", app)
        self.assertNotIn('usersSig', app)
        self.assertIn("'aria-pressed': 'false'", app)
        self.assertIn("toggleBtn.setAttribute('aria-pressed'", app)

        sec_days = app[app.index('async function loadDays('):app.index('async function renderShell(')]
        sec_users = app[app.index('function matchesUserSearch('):app.index('async function bulk(')]
        sec_users += app[app.index('function renderUsersList('):app.index('// A server managed by')]
        script = r'''
const assert = require('node:assert/strict');
let apiCalls = 0, intervals = [], clears = [], nowMs = 600000;
Date.now = () => nowMs;
global.clearInterval = id => clears.push(id);
global.setInterval = (fn, ms) => { intervals.push(ms); return intervals.length; };
global.document = {hidden: false};
const S = {view: 'home', data: {users: [
  {id: 1, name: 'alice', used_up: 10, used_down: 20, quota_gb: 5, expire_at: 0, note: '', enabled: 1},
  {id: 2, name: 'bob', used_up: 0, used_down: 0, quota_gb: 5, expire_at: 0, note: '', enabled: 0}
], node_master: ''},
  days: [], daysToday: null, daysAt: 0, daysSeq: 0, q: '', f: 'all', sort: 'id', sel: new Set(), timer: null};
let L = 'en';
const api = async () => { apiCalls++; return {days: [{day: '2026-12-05'}], today: '2026-12-05'}; };
const refresh = () => {};
''' + sec_days + r'''
let replaceCalls = 0;
const uBody = {dataset: {}, childElementCount: 0, replaceChildren(...kids) { replaceCalls++; this.childElementCount = kids.length; this.last = kids; }};
const $ = id => (id === 'uBody' ? uBody : null);
const h = (tag, props, ...kids) => ({tag, props: props || {}, kids});
const t = k => k, tn = k => k, icon = () => ({}), chip = (k, x) => ({k, x});
const FILTERS = {all: () => true, active: u => !!u.enabled, soon: u => !!u.is_soon};
const SORTS = {id: (a, b) => a.id - b.id};
const AVA = ['#111'], sealText = s => Array.from(s)[0];
const protoNames = () => [];
const usageBar = () => ({}), userState = () => ({}), localNotice = () => null;
let editing;
const expText = () => 'never', noteText = () => '', openUser = () => {}, editUser = row => {editing=row;};
const fmt = {ago: () => '1m'};
''' + sec_users + r'''
(async () => {
  await loadDays(false);
  await loadDays(false);
  assert.equal(apiCalls, 1, 'non-forced loadDays throttles within 60s');
  await loadDays(true);
  assert.equal(apiCalls, 2, 'forced loadDays bypasses 60s cache');

  S.view = 'home'; schedulePoll();
  S.view = 'users'; schedulePoll();
  assert.deepEqual(intervals, [5000, 30000]);

  renderUsersList();
  renderUsersList();
  assert.equal(replaceCalls, 1, 'identical renderUsersList call skips DOM replacement');
  const selectAll = () => uBody.last.at(-1).kids[0].kids[0].kids[0];
  assert.equal(selectAll().indeterminate, false);
  assert.equal(selectAll().props['aria-label'], 'sel_all (2)');
  // Limits not printed in the row can change without a redraw. Its edit button must read the new snapshot.
  const edit = uBody.last.at(-1).kids[1].kids.at(-1).kids.at(-1);
  S.data.users[0] = {...S.data.users[0], servers:['main'], throttle_mbps:2};
  renderUsersList();
  assert.equal(replaceCalls, 1);
  edit.props.onclick();
  assert.equal(editing, S.data.users[0]);
  S.data.users[0].used_down += 100;
  renderUsersList();
  assert.equal(replaceCalls, 2, 'traffic update invalidates user list signature');

  // When filtered by active, updating another hidden user so a chip count changes invalidates signature even while list stays identical.
  S.f = 'active';
  renderUsersList();
  assert.equal(replaceCalls, 3);
  S.data.users[1].used_down += 50; // still disabled & non-soon: chip counts unchanged
  renderUsersList();
  assert.equal(replaceCalls, 3);
  S.data.users[1].is_soon = 1; // hidden from 'active' list, but 'soon' chip count goes 0 -> 1
  renderUsersList();
  assert.equal(replaceCalls, 4, 'other filter chip count change invalidates signature');

  // Minute boundary rollover invalidates relative timestamps in signature.
  nowMs += 60000;
  renderUsersList();
  assert.equal(replaceCalls, 5, 'minute rollover refreshes relative times');

  S.f = 'all'; S.sel = new Set([1, 2]); S.q = 'ali';
  renderUsersList();
  assert.deepEqual([...S.sel], [1], 'keep matches, remove users hidden by search');
  S.q = '';
  renderUsersList();
  assert.deepEqual([...S.sel], [1], 'clearing the search must not restore a hidden selection');
  assert.equal(selectAll().indeterminate, true);
  selectAll().checked = true; selectAll().onchange();
  assert.equal(selectAll().props.checked, true);
  assert.equal(selectAll().indeterminate, false);
  assert.deepEqual([...S.sel], [1, 2]);
  S.sel.add(2); S.f = 'active';
  renderUsersList();
  assert.deepEqual([...S.sel], [1], 'filters must also narrow the action scope');
  S.data.users[0].enabled = false;
  renderUsersList();
  assert.equal(S.sel.size, 0, 'a poll can move a selected account out of the active list');
  assert.equal(selectAll().props.disabled, true);
  assert.equal(selectAll().indeterminate, false);
  S.data.users[1].enabled = true; renderUsersList();
  assert.equal(selectAll().props['aria-label'], 'sel_all (1)');
  selectAll().checked = true; selectAll().onchange();
  assert.deepEqual([...S.sel], [2], 'select all applies only to the filtered list');
  selectAll().checked = false; selectAll().onchange();
  assert.equal(S.sel.size, 0);
  assert.ok(!uBody.last.some(c => c.props?.class === 'bulk-bar'), 'no bulk bar for zero visible matches');
})().catch(e => { console.error(e); process.exit(1); });
'''
        res = subprocess.run(['node', '-'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_html_skeletons_and_css_polish_rules(self):
        idx = _read('index.html')
        mem = _read('member.html')
        css = _read('style.css')
        self.assertIn('class="boot-sk"', idx)
        self.assertIn('class="boot-sk boot-sk-m"', mem)
        self.assertIn('--danger-fg:', css)
        self.assertIn('--danger-bg:', css)
        self.assertIn('--danger-bd:', css)
        self.assertNotIn(':root[data-theme=dark] .btn.danger', css)
        self.assertNotIn(':root:not([data-theme=light]) .btn.danger', css)
        for token in ('.btn.soft{', '.btn.danger:hover{', 'a.btn:hover{text-decoration:none}',
                      'align-items:start', 'scrollbar-width:thin', '.creds.masked{',
                      '.mob-exp{', '.boot-sk{', '@media(prefers-reduced-motion:reduce)',
                      '--shadow-hover:', '.m-stats>div{', '.acct-row:focus-visible'):
            self.assertIn(token, css, token)

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_ambient_waves_daybars_skip_and_home_zero_churn(self):
        kit = _read('kit.js')
        app = _read('app.js')
        mem = _read('member.js')
        self.assertNotIn("matchMedia('(prefers-reduced-motion: reduce)')", app)
        self.assertNotIn("matchMedia('(prefers-reduced-motion: reduce)')", mem)

        sec_canvas = kit[kit.index('function measureCanvas('):kit.index('/* Server clock estimate')]
        sec_charts = kit[kit.index('/* Server clock estimate'):kit.index('/* Progress ring')]
        sec_home = app[app.index('function updateHome('):app.index('async function changePort(')]
        script = r'''
const assert = require('node:assert/strict');
let rmMatch = false, mmCalls = 0, waveDraws = 0;
const noop = () => {};
const fakeCtx = {
  setTransform: noop, clearRect: () => { waveDraws++; }, save: noop, restore: noop, rect: noop, clip: noop,
  beginPath: noop, closePath: noop, moveTo: noop, lineTo: noop, arc: noop, stroke: noop,
  fill: noop, quadraticCurveTo: noop, bezierCurveTo: noop,
  measureText: s => ({width: s.length * 6}), setLineDash: noop, fillText: noop, strokeText: noop,
  createLinearGradient: () => ({addColorStop: noop}),
  createRadialGradient: () => ({addColorStop: noop})
};
global.window = {
  devicePixelRatio: 1,
  matchMedia: q => { mmCalls++; return {get matches() { return q.includes('reduce') ? rmMatch : false; }}; },
  addEventListener: noop
};
global.document = {hidden: false, querySelectorAll: () => [], addEventListener: noop};
global.ResizeObserver = class { observe() {} disconnect() {} };
function mkEl(tag) {
  return {
    tag, dataset: {}, childElementCount: 0, textContent: '', replaceCount: 0,
    classList: {add: noop, remove: noop, toggle: noop},
    append() {}, addEventListener: noop, getContext: () => fakeCtx,
    getBoundingClientRect: () => ({width: 320, height: 160}),
    replaceChildren(...kids) { this.replaceCount++; this.childElementCount = kids.length; }
  };
}
const h = (tag, props, ...kids) => Object.assign(mkEl(tag), props || {}, {kids});
const alpha = c => c;
const fmt = {mbps: v => (v == null ? '—' : v.toFixed(1)), bytes: v => Math.round(v) + ' B'};
const KT = {now: 'now', min_ago: 'm', locale: 'en-US', no_usage: 'none', total: 'Total'};
const KT_ZH = {};
const Palette = {v: {line: '#ccc', muted: '#888', down: '#0b9e86', up: '#d4860f', text: '#111'}, mono: 'mono'};
const Ticker = {items: new Set(), add(o) { this.items.add(o); }, remove(o) { this.items.delete(o); }, start: noop, dirtyAll: noop};
const placeTip = noop;
''' + sec_canvas + '\n' + sec_charts + r'''
// 1. drawAmbientWaves throttles to ~24fps, reuses point buffer, and stops on reduced-motion
const wcv = mkEl('canvas');
assert.equal(drawAmbientWaves(wcv, 0, [['#ff6b4a', .6], ['#3fe0c5', .8]], 2), true);
assert.equal(waveDraws, 1);
const ptsRef = wcv._wave.pts;
assert.equal(drawAmbientWaves(wcv, 16, [['#ff6b4a', .6], ['#3fe0c5', .8]], 2), true);
assert.equal(waveDraws, 1, '16ms frame skipped by 42ms throttle');
assert.equal(drawAmbientWaves(wcv, 50, [['#ff6b4a', .6], ['#3fe0c5', .8]], 2), true);
assert.equal(waveDraws, 2);
assert.strictEqual(wcv._wave.pts, ptsRef, 'wave points buffer reused across frames');
rmMatch = true;
assert.equal(drawAmbientWaves(wcv, 100, [['#ff6b4a', .6]], 1), false);
assert.ok(mmCalls <= 1, 'matchMedia queried at most once');

// 2. DayBars.set skips animation reset when given identical rows + days
const dbars = new DayBars(mkEl('div'));
dbars.set([{day: '2026-12-06', upload: 10, download: 20}], ['2026-12-05', '2026-12-06']);
const firstT0 = dbars.t0;
dbars.dirty = false;
dbars.set([{day: '2026-12-06', upload: 10, download: 20}], ['2026-12-05', '2026-12-06']);
assert.equal(dbars.t0, firstT0);
assert.equal(dbars.dirty, false, 'identical DayBars.set skips redundant redraw');

// 3. updateHome() skips DOM rebuilds on unchanged 5-second polls
const dom = {};
for (const id of ['kDownS', 'kOnlineU', 'kOnlineS', 'kMonthU', 'kMonthS', 'kMemS', 'svcList', 'alerts']) dom[id] = mkEl('div');
const $ = id => dom[id] || null;
const GB = 1073741824;
let L = 'en';
const t = k => (/^al_(quota|req|fb)$/.test(k) ? n => k + n : String(k));
const tn = k => k;
const icon = () => ({}), chip = (k, x) => ({k, x}), dur = s => s + 's', last30 = () => ['2026-12-06'], loadSys = noop, go = noop;
const S = {
  days: [{day: '2026-12-06', up: 100, down: 200}], daysToday: '2026-12-06',
  charts: {
    live: {push: noop}, days: {set: noop},
    tw: {down: {set: noop}, online: {set: noop}, month: {set: noop}, mem: {set: noop}}
  },
  data: {
    online: 2, pending_requests: 0, open_feedback: 0, line_trouble: [], renew_days: 30, upgrade: {},
    users: [{id: 1, enabled: 1}, {id: 2, enabled: 0, disabled_reason: 'quota'}],
    health: {time: 1000, tx_rate: 125000, rx_rate: 62500, mem_total: 1000, mem_used: 300, load: 0.25, cpus: 1, uptime: 3600, bbr: true, kernel: '6.8'},
    settings: {reality_enabled: true, reality_port: 443, reality_target: 'example.com', hy2_enabled: true, hy2_port: 8443, hy2_hop: false, tuic_enabled: true, tuic_port: 8444, public_host: '198.51.100.1', server_cap_gb: 0},
    services: {xray: true, hysteria: true, tuic: true},
    cert: {trusted: true, names: ['198.51.100.1']}
  }
};
''' + sec_home + r'''
updateHome();
for (const id of ['kDownS', 'kOnlineS', 'kMonthS', 'kMemS', 'svcList', 'alerts']) assert.equal(dom[id].replaceCount, 1, id + ' built once');
for (let i = 0; i < 20; i++) updateHome();
for (const id of ['kDownS', 'kOnlineS', 'kMonthS', 'kMemS', 'svcList', 'alerts']) assert.equal(dom[id].replaceCount, 1, id + ' skipped 20 identical polls');
S.data.services.xray = false;
updateHome();
assert.equal(dom.svcList.replaceCount, 2, 'service change rebuilds svcList');
assert.equal(dom.alerts.replaceCount, 2, 'service outage rebuilds alerts');
'''
        res = subprocess.run(['node', '-'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_chart_ticks_are_round_in_the_unit_they_show(self):
        kit = _read('kit.js')
        script = "const assert = require('node:assert/strict');\n" + \
            kit[kit.index('function niceStep('):kit.index('function pointerX(')] + r"""
const MB = 1048576, GB = 1024 * MB;
assert.equal(niceBytesStep(28 * GB, 3), 10 * GB);      // was 9.31 GB: round in bytes only
assert.equal(niceBytesStep(700 * MB, 3), 250 * MB);
assert.equal(niceBytesStep(3 * 1024 * GB, 3), 1024 * GB);
assert.ok(niceBytesStep(0, 3) >= 1, 'an empty chart still has a step');
for (const [from, to] of [['10.0 GB', '10 GB'], ['2.50 Mbps', '2.5 Mbps'], ['20.05 GB', '20.05 GB'], ['100 GB', '100 GB'], ['50%', '50%']])
  assert.equal(trimZeros(from), to);
"""
        res = subprocess.run(['node', '-'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_member_sections_fill_two_even_columns_and_keep_their_order(self):
        mem = _read('member.js')
        script = r"""
const assert = require('node:assert/strict');
const h = (tag, attrs) => ({...attrs, kids: [], append(x) { this.kids.push(x); }});
""" + mem[mem.index('function twoColumns('):mem.index('function statusAlerts(')] + r"""
const block = (name, size) => [{name, style: {}}, size];
const blocks = [block('requests', 2), block('invites', 4), block('routing', 8), block('password', 3)];
const names = twoColumns(blocks).map(c => c.kids.map(p => p.name));
assert.deepEqual(names, [['requests', 'routing'], ['invites', 'password']]);
assert.deepEqual(blocks.map(([p]) => p.style.order), [0, 1, 2, 3]);   // a phone shows one column in this order
"""
        res = subprocess.run(['node', '-'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('.m-sections>.col{display:contents}', _read('style.css'))


if __name__ == '__main__':
    unittest.main()
