"""Tests for continuous 5s live traffic sampling, smooth spline hover, Top 5 active users, AI skeleton fix, and GitHub links."""
import json
import pathlib
import shutil
import subprocess
import unittest
from unittest import mock

from tests import test_admin as ta
from vps2vpn import cores, db, system

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / 'vps2vpn' / 'static'


class LiveRatesAndUserRatesTest(unittest.TestCase):
    def test_sample_net_rate_populates_live_ring_buffer(self):
        samples = iter([
            {'eth0': [1000, 2000]},
            {'eth0': [6000, 12000]},
            {'eth0': [16000, 22000]},
        ])
        mono = iter([100.0, 105.0, 110.0])
        with mock.patch.dict(system._last_net, clear=True), \
                mock.patch.object(system, 'net_counters', lambda: next(samples)), \
                mock.patch.object(system.time, 'monotonic', lambda: next(mono)):
            with system._net_lock:
                system._live_rates.clear()
            self.assertIsNone(system.sample_net_rate(now=1700000000))
            self.assertEqual(system.sample_net_rate(now=1700000005), (1000, 2000))
            self.assertEqual(system.sample_net_rate(now=1700000010), (2000, 2000))
            pts = system.live_rates(seconds=60, now=1700000015)
        self.assertEqual(pts, [[1700000005, 1000, 2000], [1700000010, 2000, 2000]])

    def test_live_rates_filters_old_samples_and_handles_ntp_step_back(self):
        with system._net_lock:
            system._live_rates.clear()
            system._record_live_rate_locked(1000, 10, 20)
            system._record_live_rate_locked(1001, 30, 40)  # <2s dedupes tail
            system._record_live_rate_locked(1010, 50, 60)
            self.assertEqual(list(system._live_rates), [[1001, 30, 40], [1010, 50, 60]])
            self.assertEqual(
                [list(p) for p in system._live_rates if p[0] >= 1005],
                [[1010, 50, 60]],
            )
            system._record_live_rate_locked(900, 70, 80)   # NTP jump backwards clears stale future points
            self.assertEqual(list(system._live_rates), [[900, 70, 80]])


class ApiLiveAndTopUsersTest(ta.AdminWeb):
    def test_api_sys_history_returns_live_samples_and_state_includes_user_rates(self):
        self.login()
        uid = db.add_user('alice')
        with system._net_lock:
            system._live_rates.clear()
            now = int(system.time.time())
            system._record_live_rate_locked(now - 10, 125000, 250000)
            system._record_live_rate_locked(now - 5, 250000, 500000)
        code, body, _ = self.req('GET', '/adm/api/sys-history')
        self.assertEqual(code, 200)
        hist = json.loads(body)
        self.assertIn('live', hist)
        self.assertEqual(len(hist['live']), 2)
        self.assertEqual(hist['live'][-1][1:], [250000, 500000])

        with mock.patch.object(cores, 'collect_traffic', return_value={uid: (20000, 80000)}):
            with cores._user_rates_lock:
                cores._user_rates['at'] = 0.0
                cores._user_rates['rates'] = {}
            cores.save_traffic(db.settings())
        rates = cores.user_rates()
        self.assertEqual(rates[uid], (1000, 4000))

        code, body, _ = self.req('GET', '/adm/api/state')
        self.assertEqual(code, 200)
        state = json.loads(body)
        row = next(x for x in state['users'] if x['id'] == uid)
        self.assertEqual((row['rate_up'], row['rate_down']), (1000, 4000))


class FrontendLiveChartAndUiTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_live_chart_spline_cursor_top5_skeleton_and_github_links(self):
        kit = (STATIC / 'kit.js').read_text(encoding='utf-8')
        app = (STATIC / 'app.js').read_text(encoding='utf-8')
        css = (STATIC / 'style.css').read_text(encoding='utf-8')

        # GitHub links for both server and client repositories with safe target/rel
        self.assertIn('https://github.com/xydadada/vps2vpn', app)
        self.assertIn('https://github.com/xydadada/vps2vpn-client', app)
        self.assertIn("rel: 'noopener noreferrer'", app)
        # AI panel clears children before applying skeleton height
        self.assertIn("box.replaceChildren(); box.className = 'skeleton'; box.style.height = '120px'", app)
        self.assertIn('overflow:hidden', css[css.index('.skeleton{'):css.index('@keyframes sk')])

        sec_canvas = kit[kit.index('function measureCanvas('):kit.index('/* Server clock estimate')]
        sec_charts = kit[kit.index('/* Server clock estimate'):kit.index('/* Progress ring')]
        sec_home = app[app.index('function updateHome() {'):app.index('async function changePort(')]

        script = r'''
const assert = require('node:assert/strict');
let tipCalls = [], arcs = [], fillTexts = [];
const noop = () => {};
global.window = { devicePixelRatio: 2, matchMedia: () => ({matches: false}), addEventListener: noop };
global.document = { hidden: false, querySelectorAll: () => [], addEventListener: noop };
global.ResizeObserver = class { observe() {} disconnect() {} };
const fakeCtx = {
  setTransform: noop, clearRect: noop, save: noop, restore: noop, rect: noop, clip: noop,
  beginPath: noop, closePath: noop, moveTo: noop, lineTo: noop, stroke: noop, fill: noop,
  quadraticCurveTo: noop, bezierCurveTo: noop, setLineDash: noop,
  measureText: s => ({width: s.length * 6}),
  arc: (x, y, r) => arcs.push([x, y, r]),
  fillText: (txt, x, y) => fillTexts.push(txt), strokeText: noop,
  createLinearGradient: () => ({addColorStop: noop})
};
function mkEl(tag) {
  const listeners = {};
  return {
    tag, dataset: {}, childElementCount: 0, textContent: '', style: {}, replaceCount: 0, lastKids: [],
    classList: {
      set: new Set(['hide']),
      add(c) { this.set.add(c); },
      remove(c) { this.set.delete(c); },
      contains(c) { return this.set.has(c); }
    },
    append() {},
    addEventListener(ev, fn) { listeners[ev] = fn; },
    fire(ev, arg) { if (listeners[ev]) listeners[ev](arg); },
    getContext: () => fakeCtx,
    getBoundingClientRect: () => ({left: 100, width: 400, height: 200}),
    replaceChildren(...kids) { this.replaceCount++; this.childElementCount = kids.length; this.lastKids = kids; }
  };
}
const h = (tag, props, ...kids) => Object.assign(mkEl(tag), props || {}, {kids});
const alpha = c => c;
const fmt = {mbps: v => (v == null ? '—' : v.toFixed(2)), bytes: v => Math.round(v) + ' B'};
const KT_ZH = {now: '现在', min_ago: ' 分钟前', locale: 'zh-CN', no_usage: '无', total: '合计'};
const KT = KT_ZH;
const Palette = {v: {bg: '#090d12', panel: '#10161e', line: '#1f2935', muted: '#6c7a8a', down: '#3fe0c5', up: '#ffb547', text: '#e9eef4'}, mono: 'mono'};
const Ticker = {items: new Set(), add(o) { this.items.add(o); }, remove(o) { this.items.delete(o); }, start: noop, dirtyAll: noop};
const placeTip = (tip, x, y, w, H) => { tip.classList.remove('hide'); tipCalls.push({x, y, w, H}); };
const setTipRows = (tip, head, rows) => { tip._lastHead = head; tip._lastRows = rows; };
''' + sec_canvas + '\n' + sec_charts + r'''
// 1. evalMonotoneX matches endpoints and interpolates smoothly in the interior
const pts = [[0, 100], [100, 40], [200, 80], [300, 20]];
const m = monotoneSlopes(pts);
assert.equal(evalMonotoneX(pts, m, 0), 100);
assert.equal(evalMonotoneX(pts, m, 300), 20);
const midY = evalMonotoneX(pts, m, 150);
assert.ok(midY > 40 && midY < 80, 'interior spline value stays monotonic without overshoot');

// 2. LiveChart follows pointer smoothly pixel-by-pixel (NOT stuck on sparse points)
const el = mkEl('div');
const lc = new LiveChart(el, {span: 180, delay: 7.5});
const now = Clock.now();
lc.push([
  {t: now - 150, down: 2.0, up: 0.5},
  {t: now - 90, down: 8.0, up: 1.5},
  {t: now - 30, down: 4.0, up: 1.0},
  {t: now - 2, down: 6.0, up: 1.2}
]);
el.fire('pointermove', {clientX: 220}); // x = 120 inside canvas
lc.draw(1000);
const x1 = tipCalls[tipCalls.length - 1].x;
el.fire('pointermove', {clientX: 260}); // x = 160 inside canvas
lc.draw(1016);
const x2 = tipCalls[tipCalls.length - 1].x;
assert.equal(Math.round(x2 - x1), 40, 'crosshair moves smoothly with pointer instead of freezing on one sample');
assert.ok(fillTexts.includes('3 分钟前') && fillTexts.includes('2 分钟前') && fillTexts.includes('1 分钟前') && fillTexts.includes('现在'),
  'time axis uses clean 1-minute intervals');

// pointerleave marks dirty and hides tooltip
lc.dirty = false;
el.fire('pointerleave');
assert.equal(lc.hover, null);
assert.equal(lc.dirty, true, 'pointerleave triggers redraw to clear crosshair');
assert.equal(lc.tip.classList.contains('hide'), true);

// 3. Top 5 active users ranking inside updateHome()
const dom = {};
for (const id of ['kDownS', 'kOnlineU', 'kOnlineS', 'kMonthU', 'kMonthS', 'kMemS', 'svcList', 'alerts', 'topNow']) dom[id] = mkEl('div');
const $ = id => dom[id] || null;
const GB = 1073741824;
let L = 'zh';
const t = k => (k === 'dev_n' ? (n => n + ' 台设备') : k);
const tn = k => k;
const icon = () => ({}), chip = (k, x) => ({k, x}), dur = s => s + 's', last30 = () => ['2026-12-07'], loadSys = noop, go = noop, openUser = noop;
const S = {
  livePts: [],
  days: [{day: '2026-12-07', up: 100, down: 200}], daysToday: '2026-12-07',
  charts: {
    live: {push: noop}, days: {set: noop},
    tw: {down: {set: noop}, online: {set: noop}, month: {set: noop}, mem: {set: noop}}
  },
  data: {
    online: 6, pending_requests: 0, open_feedback: 0, line_trouble: [], renew_days: 30, upgrade: {},
    users: [
      {id: 1, name: 'u1', enabled: 1, used_up: 10, used_down: 100, online: {devices: 1}, rate_down: 500000, rate_up: 100000},
      {id: 2, name: 'u2', enabled: 1, used_up: 10, used_down: 200, online: {devices: 2}, rate_down: 3000000, rate_up: 200000},
      {id: 3, name: 'u3', enabled: 1, used_up: 10, used_down: 300, online: {devices: 1}, rate_down: 0, rate_up: 0},
      {id: 4, name: 'u4', enabled: 1, used_up: 10, used_down: 400, online: {devices: 1}, rate_down: 1500000, rate_up: 100000},
      {id: 5, name: 'u5', enabled: 1, used_up: 10, used_down: 500, online: {devices: 1}, rate_down: 800000, rate_up: 50000},
      {id: 6, name: 'u6', enabled: 1, used_up: 10, used_down: 600, online: {devices: 1}, rate_down: 200000, rate_up: 10000},
      {id: 7, name: 'offline', enabled: 1, used_up: 10, used_down: 9999, online: null, rate_down: 0, rate_up: 0}
    ],
    health: {time: 1000, tx_rate: 125000, rx_rate: 62500, mem_total: 1000, mem_used: 300, load: 0.25, cpus: 1, uptime: 3600, bbr: true, kernel: '6.8'},
    settings: {reality_enabled: true, reality_port: 443, reality_target: 'example.com', hy2_enabled: true, hy2_port: 8443, hy2_hop: false, tuic_enabled: true, tuic_port: 8444, public_host: '198.51.100.1', server_cap_gb: 0},
    services: {xray: true, hysteria: true, tuic: true},
    cert: {trusted: true, names: ['198.51.100.1']}
  }
};
''' + sec_home + r'''
updateHome();
assert.equal(dom.topNow.lastKids.length, 5, 'Top 5 caps at 5 active users');
const topOrder = dom.topNow.lastKids.map(row => row.kids[1].kids[0].kids[1]);
assert.deepEqual(topOrder, ['u2', 'u4', 'u5', 'u1', 'u6'], 'Top 5 ranked by live speed descending');
updateHome();
assert.equal(dom.topNow.replaceCount, 1, 'Top 5 skips DOM rebuild when unchanged');
assert.equal(S.livePts.length, 1, 'updateHome persists live points into S.livePts');
'''
        res = subprocess.run(['node'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)

    @unittest.skipUnless(shutil.which('node'), 'needs Node.js')
    def test_liquid_pill_spring_physics_and_css_details(self):
        kit = (STATIC / 'kit.js').read_text(encoding='utf-8')
        app = (STATIC / 'app.js').read_text(encoding='utf-8')
        css = (STATIC / 'style.css').read_text(encoding='utf-8')
        # Verify overlooked CSS & accessibility details are present
        for tok in (
            '--glass-rim-grad:', 'mask-composite:exclude', '.login-card{max-width:400px;padding:',
            '.side{gap:16px;overflow-x:hidden;overflow-y:auto;', '.lg-pill{', '.has-lg-pill',
            '.check input[type=checkbox]{', '.c-sel input[type=checkbox]{', 'select,.toolbar select{',
            '.fix{margin-top:6px;', '.panel-b code:not(.code-chip)', '.panel details:not(.more)>summary{',
            '@media (prefers-reduced-transparency:reduce),(prefers-contrast:more)',
        ):
            self.assertIn(tok, css, tok)
        self.assertIn('LiquidPill.mount(', app)
        self.assertIn('LiquidPill.syncAll()', app)
        self.assertIn('ctx.rect(pl, pt - 4, plotW, plotH + 6); ctx.clip()', app)

        sec_pill = kit[kit.index('const LiquidPill=(()=>{'):kit.index('/* Liquid Glass specular sheen:')]
        script = r'''
const assert = require('node:assert/strict');
let reduced = false;
const isReducedMotion = () => reduced;
const Ticker = {items: new Set(), add(o){this.items.add(o);}, remove(o){this.items.delete(o);}, start(){}};
function mkEl(tag) {
  const cls = new Set();
  return {
    tag, style: {}, isConnected: true, offsetWidth: 200, offsetHeight: 40,
    offsetLeft: 0, offsetTop: 0, children: [],
    classList: {add: c => cls.add(c), remove: c => cls.delete(c), contains: c => cls.has(c)},
    prepend(el) { this.children.unshift(el); },
    querySelector(sel) { return this._active || null; },
  };
}
function h(tag, attrs) { const e = mkEl(tag); if (attrs && attrs.class) e.classList.add(attrs.class); return e; }
''' + sec_pill + r'''
// 1. Real spring physics converges cleanly to target and reaches idle
const st = {x: 0, y: 0, w: 100, h: 36, vx: 0, vy: 0, vw: 0, vh: 0, tx: 0, ty: 120, tw: 100, th: 36};
let steps = 0, running = true;
while (running && steps < 120) { running = LiquidPill.stepSpring(st, 1 / 60); steps++; }
assert.equal(running, false, 'damped spring settles to idle within 2 seconds');
assert.ok(steps >= 10 && steps < 80, 'spring glides over realistic frame count: ' + steps);
assert.equal(st.y, 120);
assert.equal(st.vy, 0);

// 2. Mount snaps initially, springs on switch, and snaps immediately under reduced motion
const nav = mkEl('nav');
const a1 = Object.assign(mkEl('button'), {offsetLeft: 0, offsetTop: 10, offsetWidth: 180, offsetHeight: 36});
const a2 = Object.assign(mkEl('button'), {offsetLeft: 0, offsetTop: 94, offsetWidth: 180, offsetHeight: 36});
nav._active = a1;
const inst = LiquidPill.mount(nav, '.nav-item[aria-current=page]');
assert.equal(inst.st.y, 10, 'initial mount snaps directly to active item');
assert.equal(inst.pill.style.opacity, '1');
nav._active = a2;
assert.equal(inst.sync(false), true, 'switching active item triggers spring motion');
assert.equal(inst.tick(100), true, 'first frame moves toward target with spring velocity');
assert.ok(inst.st.y > 10 && inst.st.y < 94, 'intermediate frame smoothly interpolated');
assert.ok(inst.pill.style.transform.includes('scale('), 'velocity-coupled stretch applied while gliding');

// 3. Reduced motion snaps instantaneously without animation frames
reduced = true;
nav._active = a1;
assert.equal(inst.sync(false), false, 'reduced motion skips animation');
assert.equal(inst.st.y, 10);

// 4. Hidden container hides pill cleanly and snaps on reveal without fly-in
reduced = false;
nav.offsetWidth = 0;
inst.sync(false);
assert.equal(inst.pill.style.opacity, '0', 'hidden container hides pill');
nav.offsetWidth = 200;
nav._active = a2;
assert.equal(inst.sync(false), false, 'reveal after hidden snaps directly to target');
assert.equal(inst.st.y, 94);
'''
        res = subprocess.run(['node'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_mobile_dock_stays_fixed_and_top_bar_fits(self):
        app = (STATIC / 'app.js').read_text(encoding='utf-8')
        css = (STATIC / 'style.css').read_text(encoding='utf-8')
        # .has-lg-pill must not turn the fixed mobile dock into an in-flow bar at the end of the page
        self.assertNotIn('\n.has-lg-pill{position:relative}', css)
        self.assertIn('.has-lg-pill:not(.tabbar){position:relative}', css)
        # the extra GitHub button pushed "Add user" off a 390 px wide phone screen
        self.assertIn('@media (max-width:860px){.top-gh{display:none}}', css)
        # the 30-day chart and the live chart fill the row next to the taller panel beside them
        self.assertIn('.panel.fill .chart{flex:1 1 auto}', css)
        self.assertIn("growPanel(panel(t('days_chart')", app)


# Turn off inherited AdminWeb tests so they do not run twice (see AGENTS.md).
for _name in list(vars(ta.AdminWeb)):
    if _name.startswith('test_'):
        setattr(ApiLiveAndTopUsersTest, _name, None)

if __name__ == '__main__':
    unittest.main()
