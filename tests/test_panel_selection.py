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
    def test_bulk_actions_check_scope_before_and_after_confirmation(self):
        script = """
const assert = require('node:assert/strict'), navigator = {language: 'en'};
const S = {sel: new Set([1, 2]), q: 'a', view: 'users', viewSeq: 1, pageSeq: 1, sessionSeq: 1};
const search = {value: 'a'}, view = {}, $ = id => id === 'uSearch' ? search : view;
const requests = [], dialogs = [];
let resolve, release;
const api = async (path, body) => { requests.push(body); if (body.action === 'delete') await new Promise(r => release = r); return {done: body.ids.length}; };
const confirmBox = (...args) => { dialogs.push(args); return new Promise(r => resolve = r); };
const err = e => {throw e;}, toast = () => {}, load = async () => {}, drawUsers = () => {};
""" + section('const T =', 'const PROTO =') + section('function pageCurrent(', 'function drawerCurrent(') + \
            section('async function bulk(', 'function usageBar(') + """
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
  }
  process.stdout.write('done');
})().catch(e => { console.error(e); process.exit(1); });
"""
        result = subprocess.run(['node'], input=script, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done')
