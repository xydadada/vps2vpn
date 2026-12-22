"""Run the actual settings form and validate its submitted values."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from tests import test_unit as tu
from vps2vpn import clock, db, web


SOURCE = (Path(__file__).resolve().parents[1] / 'vps2vpn/static/app.js').read_text(encoding='utf-8')
FORM = SOURCE[SOURCE.index('function drawSettings()'):SOURCE.index('function clientPanel(')]
OWNER = SOURCE[SOURCE.index('function pageCurrent('):SOURCE.index('async function saveSettings(')]
CHANGE_PORT = SOURCE[SOURCE.index('async function changePort('):SOURCE.index('/* ---------------- users')]


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class SettingsTimeZone(tu.Base):
    def submit_form(self, settings, actions=''):
        script = r'''
const fs = require('node:fs');
const assert = require('node:assert/strict');
const S = {view:'settings',data:{settings:JSON.parse(fs.readFileSync(0,'utf8')),cert:{}},viewSeq:1,brand:{name:'',logo:''}};
let L = 'en', submitted;
const nodes = [];
function h(tag, attrs, ...children) {
  const node = {tag, append(){}, dataset:{}, style:{}, type:attrs?.type || '', onclick:attrs?.onclick,
    checked:!!attrs?.checked, className:attrs?.class || '',
    children:children.flat(Infinity).filter(x=>x!=null && x!==false)};
  let value = String(attrs?.value ?? '');
  Object.defineProperty(node, 'value', {
    get:()=>value,
    set:v=>{value=tag==='select' && !node.children.some(o=>o.value===String(v)) ? '' : String(v);}
  });
  nodes.push(node);
  return node;
}
const t = key=>key==='change_port_q' || key==='port_changed' ? ()=>key : key, icon = name=>h('i',null,name);
const field = (...args)=>h('label',null,...args);
const check = field, panel = field, tip = field, chip = field;
const clientPanel = ()=>h('div'), certStatus = ()=>null, seal = ()=>h('span');
const view={replaceChildren(){},querySelector:()=>null,querySelectorAll:()=>[]},$=()=>view;
const numOrNull = v=>v==='' ? null : Number(v);
const toast = ()=>{}, err = error=>{throw error;};
const document = {querySelector:()=>null}, confirmBox = async ()=>true;
let api = async (path, body)=>{submitted=body;return {ok:true};};
const load = async ()=>{}, renderShell = async ()=>{drawSettings();};
'''
        script += OWNER + FORM + CHANGE_PORT + r'''
(async()=>{
  S.brand.logo = 'old';
  drawSettings();
''' + actions + r'''
  nodes.find(n=>n.dataset.k==='node_name').value='Changed name';
  await nodes.find(n=>n.tag==='button' && n.className==='btn primary').onclick();
  if (!submitted) throw Error('settings were not submitted');
  process.stdout.write(JSON.stringify(submitted));
})().catch(error=>{console.error(error);process.exit(1);});
'''
        result = subprocess.run(['node', '-e', script], input=json.dumps(settings),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_logo_and_port_changes_preserve_unsaved_settings(self):
        settings = dict(db.settings(), reality_enabled=True, reality_port=443, custom_direct=['old.example'])
        body = self.submit_form(settings, r'''
  const input = key=>nodes.find(n=>n.dataset.k===key);
  const button = label=>nodes.find(n=>n.tag==='button' && n.children.includes(label));
  const rules = input('custom_direct'), port = input('reality_port');
  rules.value = 'new.example';
  await button('logo_reset').onclick();
  assert.deepEqual(submitted, {brand_logo:''});
  assert.equal(S.brand.logo, '');
  assert.ok(S.settingsEdited(), 'resetting the logo must not replace the form');
  const original = api;
  let finish;
  api = (path,body)=>new Promise(resolve=>{
    assert.equal(path,'change-port');
    assert.equal(body.line,'reality');
    finish = resolve;
  });
  const changing = button('change_port').onclick();
  await Promise.resolve();
  rules.value = 'last.example';
  finish({ok:true,port:45678});
  await changing;
  assert.equal(port.value,'45678');
  assert.ok(S.settingsEdited(), 'editing rules during a port change must keep them dirty');
  rules.value = 'old.example';
  assert.equal(S.settingsEdited(),false,'the new port is already saved');
  rules.value = 'last.example';
  api = original;
''')
        self.assertEqual(body['custom_direct'], 'last.example')
        self.assertEqual(body['reality_port'], 45678)

    def test_unrelated_save_preserves_each_supported_timezone(self):
        for zone in ('UTC+5', 'UTC-7', 'UTC-9', 'UTC', 'UTC+8', 'Asia/Kolkata', ''):
            if zone and clock.valid(zone) is None:
                continue                                    # IANA names need zoneinfo (Python 3.9+ with tzdata)
            with self.subTest(zone=zone):
                db.set_settings(time_zone=zone)
                settings = db.settings()
                body = self.submit_form(settings)
                changes = web.validate_settings(body, settings)
                self.assertIsInstance(changes, dict, changes)
                db.set_settings(**changes)
                self.assertEqual(db.settings()['node_name'], 'Changed name')
                self.assertEqual(db.settings()['time_zone'], zone)

    def test_note_only_save_preserves_expiry_but_an_edited_date_is_applied(self):
        db.set_settings(time_zone='UTC+5')
        original_expiry = 1898559000  # 2030-03-01 01:30 UTC, deliberately not a day boundary
        uid = db.add_user('Expiry round trip', 0, expire_at=original_expiry)
        user = db.user(uid)
        user['expire_day'] = clock.date_of(original_expiry)
        start = SOURCE.index('  form.onsubmit = async e => {', SOURCE.index('function editUser('))
        handler = SOURCE[start:SOURCE.index("  $('drawer').replaceChildren", start)]
        for date in (user['expire_day'], '2030-03-02'):
            with self.subTest(date=date):
                script = r'''
const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const u=input.user, isNew=false, form={reportValidity:()=>true}, save={}, S={view:'home'};
const f=Object.fromEntries(Object.entries({name:u.name,quota:0,reset:0,note:'Changed note',
  ips:0,mode:'date',exp:input.date,first:0,speed:0,slow:0}).map(([k,value])=>[k,{value:String(value)}]));
const pick={changed:()=>false}, load=async()=>{}, toast=()=>{}, t=k=>k, closeDrawer=()=>{};
const err=e=>{throw e;}, api=async(path,body)=>{process.stdout.write(JSON.stringify(body));return {};};
const view={},$=()=>view;
'''
                script += OWNER + "\nconst current=pageCurrent(S.view);\n" + handler + r'''
form.onsubmit({preventDefault(){}}).catch(e=>{console.error(e);process.exit(1);});
'''
                result = subprocess.run(['node', '-e', script],
                                        input=json.dumps({'user': user, 'date': date}),
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                submitted = json.loads(result.stdout)
                self.assertNotIn('expire_at', submitted)
                if date == user['expire_day']:
                    self.assertNotIn('expire_date', submitted)
                    self.assertNotIn('expire_after_days', submitted)
                else:
                    self.assertEqual(submitted['expire_date'], date)
                    self.assertEqual(submitted['expire_after_days'], 0)
                changes = web.user_fields(submitted)
                self.assertIsInstance(changes, dict, changes)
                db.update_user(uid, **changes)
                expected = original_expiry if date == user['expire_day'] else clock.day_end(date)
                self.assertEqual(db.user(uid)['expire_at'], expected)
                self.assertEqual(db.user(uid)['note'], 'Changed note')
