from pathlib import Path
import shutil
import subprocess
import unittest


APP = (Path(__file__).resolve().parents[1] / 'vps2vpn/static/app.js').read_text(encoding='utf-8')


def section(start, end):
    at = APP.index(start)
    return APP[at:APP.index(end, at)]


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class PanelSelection(unittest.TestCase):
    def test_poll_during_confirmation_invalidates_the_whole_batch(self):
        script = """
const assert = require('node:assert/strict');
const S = {view:'users', viewSeq:1, sessionSeq:1, refreshSeq:0, f:'paused', q:'team'};
const view = {}, search = {value:S.q}, $ = id => id === 'view' ? view : id === 'uSearch' ? search : null;
let finish, latest, draws = 0;
const requests = [], messages = [], t = k => k.startsWith('q_') ? () => k : k;
const api = async (path, body) => {requests.push(body); return {done:1};};
const document = {querySelector: () => ({})}, updateReqBadges = () => {}, drawUsers = () => {draws++;};
const confirmBox = () => new Promise(r => finish = r), load = async () => {S.data = {users:latest};};
const toast = k => messages.push(k), err = e => {throw e;};
""" + section('function pageCurrent(', 'function logoField(') + \
            section('async function refresh(', '/* ---------------- overview') + \
            section('const FILTERS =', 'function usageBar(') + """
(async () => {
  const first = {id:7, enabled:false, name:'Team A'}, other = {id:8, enabled:false, name:'B', note:'Team B'};
  for (latest of [[{...first,enabled:true},other], [{...first,name:'renamed'},other], [other]]) {
    S.data = {users:[first,other]}; S.sel = new Set([7,8]);
    const before = draws, deleting = bulk('delete');
    await refresh(false);
    assert.equal(draws, before, 'the open dialog defers the list redraw');
    finish(true); await deleting;
    assert.deepEqual(requests, [], 'do not submit a stale account or silently delete the remaining match');
    assert.equal(messages.pop(), 'selection_changed');
    assert.equal(draws, before + 1);
  }
  process.stdout.write('done');
})().catch(e => { console.error(e); process.exit(1); });
"""
        result = subprocess.run(['node'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done')

    def test_bulk_actions_check_scope_before_and_after_confirmation(self):
        script = """
const assert = require('node:assert/strict'), navigator = {language: 'en'};
const S = {sel: new Set([1, 2]), q: 'a', view: 'users', viewSeq: 1, pageSeq: 1, sessionSeq: 1};
S.data = {users:[1,2,3,4].map(id => ({id, name:'a' + id}))};
const search = {value: 'a'}, view = {}, $ = id => id === 'uSearch' ? search : view;
const requests = [], dialogs = [];
let resolve, release;
const api = async (path, body) => { requests.push(body); if (body.action === 'delete') await new Promise(r => release = r); return {done: body.ids.length}; };
const confirmBox = (...args) => { dialogs.push(args); return new Promise(r => resolve = r); };
const messages=[], modal=async()=>5;
let failReload=false;
const err = e => {throw e;}, toast = (...args) => messages.push(args), load = async () => {
  if(failReload){S.sel.add(4);throw Error('offline');}
  S.usersNeedRefresh=false;
}, drawUsers = () => {};
""" + section('const T =', 'const PROTO =') + section('function pageCurrent(', 'function logoField(') + \
            section('const FILTERS =', 'function usageBar(') + """
(async () => {
  for (L of ['zh', 'en']) {
    S.sel = new Set([1, 2]);
    const cancel = bulk('reset');
    assert.equal(requests.length, 0, 'no silent reset');
    const [title, warning] = dialogs.pop();
    assert.ok(title.includes('2'));
    assert.ok(warning.includes(L === 'zh' ? '临时加量' : 'top-up'));
    resolve(false); await cancel;
    assert.equal(requests.length, 0);
    const stale = bulk('reset');
    S.sel.delete(2); S.sel.add(3);
    resolve(true); await stale;
    assert.equal(requests.length, 0, 'selection changed while the dialog was open');
    search.value = 'abc';
    await bulk('disable');
    assert.equal(requests.length, 0, 'pending search must not apply a selection from the previous result');
    search.value = S.q;
    const confirmed = bulk('reset');
    resolve(true); await confirmed;
    assert.deepEqual(requests.pop(), {ids: [1, 3], action: 'reset', value: 0});
    const pending = bulk('delete');
    resolve(true); await Promise.resolve();
    S.sel.add(4); release(); await pending;
    assert.deepEqual(requests.pop().ids, [1, 3]);
    assert.deepEqual([...S.sel], [4], 'an old delete receipt must not clear newer selections');
    for (const action of ['add_extra','extend','add_gb']) {
      S.sel = new Set([1, 3]);failReload=true;
      await bulk(action);
      assert.deepEqual(requests.pop(),{ids:[1,3],action,value:5});
      assert.deepEqual([...S.sel],[4],'do not leave a completed batch selected for a duplicate grant');
      assert.ok(T[L].users_refresh_failed);
      assert.deepEqual(messages.pop(),[t('users_refresh_failed'),'err']);
      await bulk(action);
      assert.equal(requests.length,0,'a selection change does not confirm the balance');
      failReload=false; await load();
    }
    failReload=false;
  }
  process.stdout.write('done');
})().catch(e => { console.error(e); process.exit(1); });
"""
        result = subprocess.run(['node'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done')
