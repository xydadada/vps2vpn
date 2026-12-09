"""#442: the Overview's 5 s poll asks only for what moves (GET api/state?part=live); server side in test_admin."""
import shutil
import subprocess
import unittest
from pathlib import Path


SOURCE = (Path(__file__).resolve().parents[1] / 'vps2vpn/static/app.js').read_text(encoding='utf-8')


def section(start, end):
    return SOURCE[SOURCE.index(start):SOURCE.index(end, SOURCE.index(start))]


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class LivePoll(unittest.TestCase):
    def run_js(self, code):
        prelude = '''
const assert = require('node:assert/strict');
const S = {data:null, days:[], charts:{}, view:'home', viewSeq:1, refreshSeq:0, refreshing:false, loadSeq:0, daysSeq:0, sysSeq:0};
let L = 'en';
const KT = {locale:'en-US'};
const Clock = {seen() {}};
const setLang = l => { L = l; };
const t = key => key, toast = () => {}, err = () => {};
const elements = {view:{}, syncInfo:{textContent:''}, livePill:{classList:{add() {}, remove() {}}}};
const $ = id => elements[id];
const document = {querySelector:() => null};
const updateReqBadges = () => {}, updateHome = () => {}, drawUsers = () => {}, go = () => {};
const calls = [];
let replies = {};
const api = path => { calls.push(path); return Promise.resolve(JSON.parse(JSON.stringify(replies[path.startsWith('state') ? path : 'traffic']))); };
const states = () => calls.filter(c => c.startsWith('state'));
'''
        functions = section('function pageCurrent(', 'async function renderShell(')
        functions += section('async function refresh(', '/* ---------------- overview')
        script = prelude + functions + '\n(async()=>{' + code + '})().catch(e=>{console.error(e);process.exit(1);});'
        r = subprocess.run(['node', '-e', script], text=True, capture_output=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_home_poll_merges_live_part_and_reloads_whole_state_every_30_s(self):
        self.run_js('''
const user = (id, extra) => Object.assign({id, name:'u' + id, enabled:1, online:null, rate_up:0, rate_down:0, used_up:0, used_down:0}, extra);
replies = {
  state: {version:'1', settings:{language:'en'}, health:{time:1}, online:1, pending_requests:0, open_feedback:0,
          users:[user(1, {online:{ips:['a']}, rate_down:9}), user(2), user(3)]},
  'state?part=live': {part:'live', version:'1', health:{time:2}, online:1, log:['x'], services:{xray:true}, pending_requests:2, open_feedback:1,
          users:[{id:3, online:{ips:['b']}, rate_up:1, rate_down:2, used_up:3, used_down:4, last_seen:5}, {id:99, online:null, rate_up:1, rate_down:1}]},
  traffic: {days:[], today:'2026-12-09'},
};
await refresh(false);                        // the first load is whole
assert.deepEqual(states(), ['state']);
await refresh(false);                        // then the light part
assert.equal(states().pop(), 'state?part=live');
const by = id => S.data.users.find(u => u.id === id);
assert.equal(by(1).online, null); assert.equal(by(1).rate_down, 0);     // went idle
assert.equal(by(3).rate_down, 2); assert.equal(by(3).used_down, 4); assert.equal(by(3).name, 'u3');
assert.equal(S.data.users.length, 3);        // an id the whole state does not know yet waits for it
assert.equal(S.data.pending_requests, 2); assert.equal(S.data.health.time, 2);
assert.equal(S.data.settings.language, 'en');
S.fullAt = Date.now() - 31000;
await refresh(false);
assert.equal(states().pop(), 'state');
await refresh(true);                         // the Refresh button always loads it all
assert.equal(states().pop(), 'state');
S.view = 'users';
await refresh(false);
assert.equal(states().pop(), 'state');
''')

    def test_new_panel_version_loads_whole_state(self):
        self.run_js('''
replies = {
  state: {version:'2', settings:{language:'en'}, health:{time:1}, users:[]},
  'state?part=live': {part:'live', version:'3', health:{time:2}, users:[]},
  traffic: {days:[], today:null},
};
await refresh(false); await refresh(false);
assert.deepEqual(states(), ['state', 'state?part=live', 'state']);
''')


if __name__ == '__main__':
    unittest.main()
