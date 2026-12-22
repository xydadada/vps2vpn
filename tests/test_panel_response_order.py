"""Exercise production panel requests with deliberately reordered promises."""
from pathlib import Path
import shutil
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / 'vps2vpn/static/app.js').read_text(encoding='utf-8')


def section(start, end):
    return SOURCE[SOURCE.index(start):SOURCE.index(end, SOURCE.index(start))]


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class PanelResponseOrder(unittest.TestCase):
    def run_node(self, script):
        result = subprocess.run(['node', '-'], input=script, encoding='utf-8', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done', 'the awaited scenario must finish')

    def run_js(self, code):
        prelude = '''
const assert = require('node:assert/strict');
const S = {data:null, days:[], charts:{}, view:'settings', viewSeq:1,
  refreshSeq:0, refreshing:false, loadSeq:0, daysSeq:0, sysSeq:0};
let L = 'en', redraws = 0;
const KT = {locale:'en-US',failed:'failed'}, errText = text => text;
const Clock = {seen() {}};
const setLang = l => { L = l; };
const messages = [], errors = [], t = key => key;
const toast = text => messages.push(text), err = e => errors.push(e.message);
const h = (tag, attrs) => ({...attrs}), check = (label, input) => Object.assign(input, {note:label[1]});
const elements = {
  settingsNotice:{},
  view:{querySelector:()=>null}, syncInfo:{textContent:''},
  livePill:{stale:false, classList:{
    add() {elements.livePill.stale=true;}, remove() {elements.livePill.stale=false;}
  }}
};
const $ = id => elements[id];
const document = {querySelector:() => null};
const updateReqBadges = () => {}, updateHome = () => {}, drawUsers = () => {};
const go = () => {redraws++;};
const pending = [];
const api = (path,body) => new Promise((resolve,reject) => pending.push({path,body,resolve,reject}));
const state = name => ({name, settings:{language:'en'}, health:{time:1}});
const settle = async () => {for(let i=0;i<8;i++) await Promise.resolve();};
'''
        functions = section('function pageCurrent(', 'async function renderShell(')
        functions += section('async function refresh(', '/* ---------------- overview')
        functions += section('async function loadSys(', 'function updateHome(')
        self.run_node(prelude + functions +
                      '\n(async()=>{' + code + '\n})().then(()=>{process.stdout.write("done");},e=>{console.error(e);process.exit(1);});')

    def test_older_state_reply_cannot_overwrite_newer_refresh(self):
        self.run_js('''
const old = load(), fresh = load();
pending[1].resolve(state('fresh')); await fresh;
pending[0].resolve(state('old')); await old;
assert.equal(S.data.name, 'fresh');
''')

    def test_home_poll_does_not_discard_a_new_accounts_full_snapshot(self):
        self.run_js('''
S.view='home'; S.fullAt=Date.now();
S.data={...state('old'),version:'1',users:[{id:1}]};
const saved=reloadSavedUsers(()=>true);
assert.equal(pending[0].path,'state');
const poll=refresh(false);
if(pending[1])pending[1].resolve({version:'1',users:[],health:{time:2}});
pending[0].resolve({...state('new'),version:'1',users:[{id:1},{id:2}]});
assert.equal(await saved,true);
assert.deepEqual(S.data.users.map(u=>u.id),[1,2],'openUser needs the newly created account');
await settle();
for(const item of pending.slice(1))item.resolve({days:[]});
await poll;
assert.equal(pending.length,1);
const next=refresh(false);
assert.equal(pending[1].path,'state?part=live');
pending[1].resolve({version:'1',users:[],health:{time:3}});
await settle();if(pending[2])pending[2].resolve({days:[]});
await next;
assert.equal(S.data.users.length,2);
''')

    def test_older_traffic_failure_cannot_clear_newer_history(self):
        self.run_js('''
const old = loadDays(), fresh = loadDays();
pending[1].resolve({days:[{day:'2030-01-01',up:1,down:2}]}); await fresh;
pending[0].reject(Error('old failure')); await old;
assert.equal(S.days.length, 1);
''')

    def test_manual_refresh_cannot_displace_the_post_grant_balance(self):
        self.run_js('''
S.view='users'; S.data=state('old');
const saving=saveUserChange(()=>api('grant'),()=>{});
pending[0].resolve({ok:true}); await settle();
assert.equal(pending[1].path,'state');
await refresh(true);
assert.equal(pending.length,2,'the manual refresh must not retire the balance read');
assert.equal(messages.at(-1),'syncing');
pending[1].resolve(state('updated'));
assert.equal((await saving).loaded,true);
assert.equal(S.data.name,'updated');
assert.equal(userSnapshotBlocked(),false);
''')

    def test_superseded_balance_needs_a_successful_full_read_before_another_grant(self):
        self.run_js('''
S.view='home'; S.data=state('old'); S.fullAt=Date.now();
let warningsRemoved=0;
elements.toasts={lastElementChild:{isConnected:true,remove(){warningsRemoved++;}}};
const saving=saveUserChange(()=>api('grant'),()=>{});
pending[0].resolve({ok:true}); await settle();
const newer=load();
pending[2].reject(Error('offline')); await newer.catch(()=>{});
pending[1].resolve(state('superseded'));
assert.equal((await saving).loaded,false);
assert.equal(S.data.name,'old');
await saveUserChange(()=>api('grant'),()=>{});
assert.equal(pending.length,3);
assert.equal(messages.at(-1),'users_refresh_failed');
const poll=refresh(false);
assert.equal(pending[3].path,'state','a live-only update cannot restore the account snapshot');
pending[3].resolve(state('confirmed')); await settle();
pending[4].resolve({days:[]}); await poll;
assert.equal(S.data.name,'confirmed');
assert.equal(userSnapshotBlocked(),false);
assert.equal(warningsRemoved,1,'retire the refresh warning once the balance is current');
const next=reloadSavedUsers(()=>true), newest=load();
pending[6].resolve(state('newest')); await newest;
pending[5].reject(Error('older failure'));
assert.equal(await next,true,'a later full snapshot already contains the write');
assert.equal(S.data.name,'newest');
''')

    def test_old_refresh_error_cannot_mark_newer_success_stale(self):
        self.run_js('''
const old = refresh(false), fresh = refresh(true);
pending[1].resolve(state('fresh')); await settle();
pending[2].resolve({days:[]}); await fresh;
const status = elements.syncInfo.textContent;
pending[0].reject(Error('old 503')); await old;
assert.equal(elements.livePill.stale, false);
assert.equal(elements.syncInfo.textContent, status);
''')

    def test_settings_save_does_not_redraw_after_navigation(self):
        self.run_js('''
const saved = saveSettings({node_name:'new'}, () => {redraws++;});
S.view = 'users'; S.viewSeq++;
pending[0].resolve({}); await saved;
assert.equal(redraws, 0);
assert.equal(pending.length, 1, 'the retired page does not initiate a new state request');
''')

    def test_quick_setting_reconciles_failed_writes_without_repeating_them(self):
        self.run_js('''
S.data = state('current');
const changes = [], input = quickSetting('client_devices', false, on => changes.push(on));
input.checked = true;
const first = input.onchange();
assert.equal(input.disabled, true);
await input.onchange();
assert.equal(pending.length, 1);
assert.deepEqual(pending[0].body, {client_devices:true});
pending[0].reject(Error('rejected')); await settle();
assert.equal(pending[1].path, 'state');
assert.equal(input.disabled, true);
pending[1].resolve({settings:{client_devices:false}}); await first;
assert.equal(input.checked, false);
assert.equal(input.disabled, false);
assert.deepEqual(errors, []);
assert.equal(input.note.textContent, 'rejected');
assert.equal(input.note.className, 'setting-note failed');
assert.equal(input.note.role, 'status');
assert.deepEqual(messages, []);
input.checked = true;
const second = input.onchange();
assert.equal(input.note.textContent, '');
pending[2].reject(Error('response lost')); await settle();
pending[3].resolve({settings:{client_devices:true}}); await second;
assert.equal(input.checked, true);
assert.equal(S.data.settings.client_devices, true);
assert.deepEqual(changes, [true]);
assert.deepEqual(messages, []);
assert.equal(input.note.textContent, 'quick_saved');
assert.equal(input.note.className, 'setting-note');
input.checked = false;
const third = input.onchange();
pending[4].resolve({}); await settle();
pending[5].reject(Error('offline')); await third;
assert.equal(input.checked, true, 'keep the last confirmed value when neither response is usable');
assert.equal(input.disabled, false);
assert.equal(input.note.textContent, 'failed');
assert.deepEqual(errors, []);
assert.deepEqual(messages, []);
input.checked = false;
const fourth = input.onchange();
pending[6].resolve({ok:true}); await fourth;
assert.deepEqual(changes, [true,false]);
assert.equal(S.data.settings.client_devices, false);
assert.equal(pending.length, 7);
''')

    def test_quick_setting_readback_belongs_to_its_original_page(self):
        self.run_js('''
S.data = state('current');
const input = quickSetting('member_enabled', false, () => {redraws++;});
input.checked = true;
const saving = input.onchange();
pending[0].reject(Error('response lost')); await settle();
S.viewSeq += 2;
pending[1].resolve({settings:{member_enabled:true}}); await saving;
assert.equal(S.data.settings.member_enabled, undefined);
assert.equal(redraws, 0);
assert.deepEqual(errors, []);
assert.deepEqual(messages, []);
''')

    def test_poll_started_before_switch_save_keeps_confirmation_and_other_new_data(self):
        self.run_js('''
S.data = state('current');
const input = quickSetting('member_enabled', false, on => {S.data.member_url = on ? 'member' : '';});
const poll = load();
input.checked = true;
const save = input.onchange();
pending[1].resolve({ok:true}); await save;
const old = state('polled');
old.settings.member_enabled = false;
old.member_url = '';
pending[0].resolve(old); await poll;
assert.equal(S.data.name, 'polled');
assert.equal(S.data.settings.member_enabled, true);
assert.equal(S.data.member_url, 'member');
const later = load();
pending[2].resolve({...state('newer'), settings:{language:'en',member_enabled:false}}); await later;
assert.equal(S.data.settings.member_enabled, false);
''')

    def test_manual_refresh_does_not_discard_edits_made_while_waiting(self):
        self.run_js('''
const first = refresh(true);
pending[0].resolve(state('new')); await settle();
S.settingsEdited = () => true;
pending[1].resolve({days:[]}); await first;
assert.equal(S.data.name, 'new');
assert.equal(redraws, 0);
assert.deepEqual(messages, ['refresh_kept']);
S.settingsEdited = () => false;
const second = refresh(true);
pending[2].resolve(state('newer')); await settle();
pending[3].resolve({days:[]}); await second;
assert.equal(redraws, 1);
''')

    def test_settings_edits_during_post_or_reload_survive_and_can_be_saved(self):
        save = section('  const formValue = el =>', "  $('view').replaceChildren(h('section', {class: 'page'},\n    panel(t('s_proto')")
        self.run_js('''
const current = pageCurrent('settings', true), renderedLang = L, saveBtn = {};
const name = {dataset:{k:'node_name'},type:'text',value:'first'};
const numOrNull = v => v === '' ? null : Number(v);
const port = {dataset:{k:'reality_port'},type:'number',value:''};
const enabled = {dataset:{k:'hy2_enabled'},type:'checkbox',checked:false};
const inputs = [name, enabled, port, {dataset:{k:'reality_enabled'},type:'checkbox',checked:true}];
const redraw = () => {redraws++;};
''' + save + '''
const first = saveBtn.onclick();
await saveBtn.onclick(); assert.equal(pending.length,1);
name.value = 'second';
assert.equal(pending[0].body.node_name,'first');
assert.equal(pending[0].body.reality_port,null);
pending[0].resolve({ok:true}); await settle();
pending[1].resolve(state('first')); await first;
assert.equal(elements.settingsNotice.textContent, 'kept_edits');
assert.equal(redraws,0);
assert.equal(saveBtn.disabled,false);
const second = saveBtn.onclick();
assert.equal(pending[2].body.node_name,'second');
pending[2].resolve({ok:true}); await settle();
enabled.checked = true;
port.value = '443';
pending[3].resolve(state('second')); await second;
assert.equal(redraws,0);
const third = saveBtn.onclick();
assert.equal(pending[4].body.hy2_enabled,true);
assert.equal(pending[4].body.reality_port,443);
pending[4].resolve({ok:true}); await settle();
pending[5].resolve(state('third')); await third;
assert.equal(redraws,1);
assert.deepEqual(messages,[]);
assert.equal(elements.settingsNotice.textContent, 'saved');
const invalid = saveBtn.onclick();
pending[6].resolve({}); await invalid;
assert.equal(pending.length, 7);
assert.equal(elements.settingsNotice.textContent, 'failed');
assert.equal(elements.settingsNotice.className, 'setting-note failed');
assert.deepEqual(errors, []);
assert.equal(saveBtn.disabled, false);
assert.equal(redraws, 1);
''')

    def test_reverting_to_the_original_value_during_save_survives_refresh(self):
        save = section('  const formValue = el =>', "  $('view').replaceChildren(h('section', {class: 'page'},\n    panel(t('s_proto')")
        baseline = section('  savedValues = inputs.map(', '\n}')
        self.run_js('''
const current = pageCurrent('settings', true), renderedLang = L, saveBtn = {}, pick = {};
const name = {dataset:{k:'node_name'},type:'text',value:'A'};
const toggle = {dataset:{k:'hy2_enabled'},type:'checkbox',checked:false};
const port = {dataset:{k:'reality_port'},type:'number',value:''};
const numOrNull = v => v === '' ? null : Number(v);
const inputs = [name, toggle, port, {dataset:{k:'reality_enabled'},type:'checkbox',checked:true}];
const redraw = () => {redraws++;};
''' + save + baseline + '''
name.value = 'B'; toggle.checked = true; port.value = '443';
const saving = saveBtn.onclick();
name.value = 'A';
pending[0].resolve({ok:true}); await settle();
toggle.checked = false; port.value = '';
const fresh = state('saved');
Object.assign(fresh.settings, pending[0].body);
pending[1].resolve(fresh); await saving;
assert.ok(S.settingsEdited(), 'the original values are now unsaved edits');
const refreshing = refresh(true);
pending[2].resolve(fresh); await settle(); pending[3].resolve({days:[]}); await refreshing;
assert.equal(redraws, 0);
assert.deepEqual(messages, ['refresh_kept']);
assert.equal(elements.settingsNotice.textContent, 'kept_edits');
name.value = 'B'; toggle.checked = true;
assert.ok(S.settingsEdited(), 'a cleared numeric field is still an edit');
port.value = '443'; port.oninput();
assert.equal(S.settingsEdited(), false);
assert.equal(elements.settingsNotice.textContent, '');
toggle.checked = false; toggle.oninput();
assert.equal(elements.settingsNotice.textContent, 'unsaved');
assert.ok(S.settingsEdited(), 'a reverted checkbox is still an edit');
const failed = saveBtn.onclick();
pending[4].reject(Error('rejected')); await failed;
assert.ok(S.settingsEdited(), 'a failed write must not move the baseline');
const retry = saveBtn.onclick();
toggle.checked = true;
pending[5].resolve({ok:true}); await settle(); pending[6].reject(Error('offline')); await retry;
assert.ok(S.settingsEdited(), 'a confirmed write still counts if the reload failed');
assert.equal(elements.settingsNotice.textContent, 'offline');
assert.deepEqual(errors, []);
''')

    def test_saving_the_form_does_not_retire_a_pending_switch(self):
        save = section('  const formValue = el =>', "  $('view').replaceChildren(h('section', {class: 'page'},\n    panel(t('s_proto')")
        self.run_js('''
S.data = state('original');
const current = pageCurrent('settings', true), renderedLang = L, saveBtn = {};
const inputs = [{dataset:{k:'reality_enabled'},type:'checkbox',checked:true}];
const redraw = () => { S.pageSeq++; redraws++; };
const toggle = quickSetting('client_devices', false);
elements.view.querySelector = () => toggle.disabled ? toggle : null;
''' + save + '''
toggle.checked = true;
const switching = toggle.onchange(), saving = saveBtn.onclick();
pending[1].resolve({ok:true}); await settle();
pending[2].resolve(state('saved')); await saving;
assert.equal(redraws, 0);
pending[0].resolve({ok:true}); await switching;
assert.equal(S.data.settings.client_devices, true);
assert.equal(toggle.disabled, false);
''')

    def test_check_targets_only_applies_a_result_to_an_unchanged_field(self):
        pick = section('  pick.onclick = async () => {', '  const proto = (k, title, desc, ...grid)')
        self.run_js('''
const current = pageCurrent('settings', true), pick = {}, pickRes = {}, target = {value:'first',oninput(){this.edited=true;}};
''' + pick + '''
const checkFirst = pick.onclick();
target.value = 'manual';
pending[0].resolve({best:'old', results:[]}); await checkFirst;
assert.equal(target.value,'manual');
assert.deepEqual(messages,['target_kept']);
const checkAgain = pick.onclick();
pending[1].resolve({best:'chosen',results:[]}); await checkAgain;
assert.equal(target.value,'chosen');
assert.equal(target.edited,true);
assert.equal(pick.disabled,false);
''')

    def test_older_system_history_cannot_overwrite_newer_sample(self):
        self.run_js('''
const old = loadSys(true), fresh = loadSys(true);
pending[1].resolve({points:[[600,2,3,4,5]]}); await fresh;
pending[0].resolve({points:[[300,8,9,10,11]]}); await old;
assert.equal(S.sys[0].t, 750);
''')

    def test_settings_button_preserves_the_page_selected_while_saving(self):
        save = section('  const formValue = el =>', "  $('view').replaceChildren(h('section', {class: 'page'},\n    panel(t('s_proto')")
        self.run_js('''
const current = pageCurrent('settings', true), saveBtn = {}, inputs = [
  {dataset:{k:'reality_enabled'},type:'checkbox',checked:true}
];
const drawSettings = () => {redraws++;}, renderShell = async () => {redraws++;};
''' + save + '''
const saving = saveBtn.onclick();
S.view='users'; S.viewSeq++;
pending[0].resolve({}); await saving;
assert.equal(redraws, 0);
assert.equal(pending.length, 1);
''')

    def test_retry_after_lost_batch_response_reuses_only_the_uncertain_request(self):
        self.run_node('''
const assert=require('node:assert/strict'),S={sessionSeq:1},KT={net:'offline'};
let fail=true, keys=[];
const crypto=require('node:crypto').webcrypto;
const fetch=async(path,opts)=>{
  keys.push(opts.headers['X-V2V-Request']);
  if(fail)throw Error('offline');
  return {status:200,ok:true,json:async()=>({ok:true})};
};
''' + section('async function api(', 'const err =') + '''
(async()=>{
  const send=(value=5)=>api('users-bulk',{action:'add_extra',ids:[1],value});
  await assert.rejects(send());fail=false;
  await send();await send();
  assert.match(keys[0],/^[a-f0-9-]{32,36}$/);
  assert.equal(keys[0],keys[1]);
  assert.notEqual(keys[1],keys[2]);
  fail=true;await assert.rejects(send());fail=false;await send(7);
  assert.notEqual(keys[3],keys[4]);
  S.sessionSeq++;await send();
  assert.notEqual(keys[3],keys[5]);
  await api('settings',{});
  assert.equal(keys[6],undefined);
  fail=true;await assert.rejects(api('users',{name:'Team'}));
  fail=false;await api('users',{name:'Team'});
  assert.ok(keys[7]);
  assert.equal(keys[7],keys[8]);
  await api('users/1/save',{note:'edited'});
  assert.equal(keys[9],undefined);
  process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
''')

    def test_reselecting_the_same_accounts_in_another_order_retries_one_grant(self):
        self.run_node('''
const assert=require('node:assert/strict'),S={sessionSeq:1},KT={net:'offline'};
const requests=[],crypto=require('node:crypto').webcrypto;
const fetch=async(path,opts)=>{
  requests.push([opts.headers['X-V2V-Request'],opts.body]);
  if(requests.length===1)throw Error('lost receipt');
  return {status:200,ok:true,json:async()=>({ok:true})};
};
''' + section('async function api(', 'const err =') + '''
(async()=>{
  const send=ids=>api('users-bulk',{ids, action:'add_extra', value:5});
  const ids=[15,2];
  await assert.rejects(send(ids));
  await send([2,15]);
  assert.deepEqual(requests[1],requests[0]);
  assert.deepEqual(ids,[15,2]);
  await send([2,15]);
  assert.notEqual(requests[2][0],requests[1][0]);
  process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
''')

    def test_an_old_unauthorized_reply_cannot_sign_out_a_new_session(self):
        api = section('async function api(', 'const err =')
        self.run_node('''
const assert=require('node:assert/strict'), S={sessionSeq:1}, KT={};
let resolve, logins=0;
const fetch=()=>new Promise(r=>{resolve=r;});
const renderLogin=()=>{logins++;S.sessionSeq++;};
''' + api + '''
(async()=>{
  const old=api('state').catch(e=>e.message);
  S.sessionSeq++;
  resolve({status:401,ok:false,json:async()=>({})});
  assert.equal(await old,'login');
  assert.equal(logins,0);
  const current=api('state').catch(e=>e.message);
  resolve({status:401,ok:false,json:async()=>({})});
  assert.equal(await current,'login');
  assert.equal(logins,1);
  process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
''')
