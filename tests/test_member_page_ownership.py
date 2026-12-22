"""Exercise real member callbacks with controlled network, dialog and clipboard promises."""
from pathlib import Path
import shutil
import subprocess
import unittest


STATIC = Path(__file__).resolve().parents[1] / 'vps2vpn/static'
SOURCE = (STATIC / 'member.js').read_text(encoding='utf-8')
KIT = (STATIC / 'kit.js').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class MemberPageOwnership(unittest.TestCase):
    def run_js(self, code):
        # Keep production renderers and action closures; only layout/canvas/platform IO are stubs.
        source = SOURCE[:SOURCE.index('/* ---------- sign in')]
        source += SOURCE[SOURCE.index('function renderLogin('):SOURCE.rindex('boot();')]
        clipboard = KIT[KIT.index('async function copyText('):KIT.index('/* ---------- animation loop')]
        prelude = r'''
const assert = require('node:assert/strict');
const deferred = () => { let resolve, reject; const promise = new Promise((a,b) => {resolve=a;reject=b;}); return {promise,resolve,reject}; };
const nodes = [], frames = [], pending = [], confirmations = [], dialogs = [], copied = [], notices = [], navigations = [];
let clipboardWait = null, dialogWait = null, dialogValue = false;
let KT = {net:'network failed',failed:'failed',copied:'Copied · ',manual:'Copy it manually',manual_tip:'Copy',manual_no:'no luck',copy:'Copy it',ok:'OK'};
const navigator = {language:'en',userAgent:'',clipboard:{writeText(text) {copied.push(text);return clipboardWait ? clipboardWait.promise : Promise.resolve();}}};
const textOf = n => n == null ? '' : typeof n !== 'object' ? String(n) : (n.textContent || '') + (n.children || []).map(textOf).join('');
const h = (tag, attrs, ...children) => {
  const node = {tag,style:{},attrs:attrs || {},children:children.flat().filter(x=>x!=null && x!==false),
    value:attrs?.value ?? (tag==='textarea' ? children.join('') : ''),
    focus() {},select() {},setSelectionRange() {},remove() {this.gone=true;},setAttribute(k,v) {this.attrs[k]=v;},replaceChildren(...kids) {this.children=kids.flat();},append(...kids) {this.children.push(...kids);}};
  for (const [key,value] of Object.entries(attrs || {})) if (key.startsWith('on')) node[key]=value;
  node.reportValidity = () => true;
  node.firstChild=node.children[0]; nodes.push(node); return node;
};
let oldCopy = false, openDialogs = [];
const commands = [], document = {documentElement:{lang:''},activeElement:null,querySelectorAll:()=>openDialogs,
  body:{replaceChildren(node) {frames.push(node);},append(node) {node.box='page';}},
  addEventListener(k,f) {(heard[k] ||= []).push(f);},removeEventListener(k,f) {heard[k]=(heard[k]||[]).filter(x=>x!==f);},
  execCommand(name) {const field=nodes.at(-1);commands.push([name,field.box,field.value]);return oldCopy;}};
const heard = {}, addEventListener = document.addEventListener, removeEventListener = document.removeEventListener;
const icon = key => key, fmt = {bytes:String,pct:String,time:String}, sealText = c => c || 'V';
const Theme = {mount() {},apply() {},get() {return 'auto';}}, Ring = class {set() {}}, DayBars = class {set() {}}, dayWindow = () => [];
const frame = node => document.body.replaceChildren(node), errText = text => text;
const toast = (...args) => notices.push(args);
const confirmBox = () => {const d=deferred(); confirmations.push(d);return d.promise;};
const modal = opts => {dialogs.push(opts);return dialogWait ? dialogWait.promise : Promise.resolve(dialogValue);};
const fetch = (url, opt) => {const d=deferred();pending.push({url,opt,...d});return d.promise;};
const answer = (index, data, status=200) => pending[index].resolve({status,ok:status===200,json:async()=>data});
const history = {replaceState() {}}, location = {pathname:'/member/',replace(value) {navigations.push(value);}}, window = {scrollTo() {}};
const flush = async () => {for(let i=0;i<16;i++) await Promise.resolve();};
const findButton = text => [...nodes].reverse().find(n=>n.tag==='button' && textOf(n).endsWith(text));
const member = name => ({name,sub_url:'https://example.com/s/REDACTED',used_up:0,used_down:0,quota_gb:0,
  enabled:true,import:{},history:[],requests:[],invites:[],invitees:[],capacity:5});
'''
        helpers = r'''
M.hello = {mode:'login',member_url:'https://example.com/member/'};
const showHome = async name => {const i=pending.length,p=renderHome();answer(i,member(name));await p;};
const startRotation = async () => {const p=findButton(t('rotate')).onclick();confirmations.at(-1).resolve(true);await flush();return {done:p,request:pending.length-1};};
(async()=>{
'''
        result = subprocess.run(
            ['node', '-'], input=prelude + clipboard + source + helpers + code +
            '\n})().then(()=>process.stdout.write("done")).catch(e=>{console.error(e);process.exit(1);});',
            encoding='utf-8', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done', 'the async scenario must complete')

    def test_balance_distinguishes_unlimited_from_fully_shared_and_used_up(self):
        self.run_js(r'''
const show=async (quota,effective,used)=>{
  const ready=renderHome();
  answer(pending.length-1,{...member('name'),quota_gb:quota,quota_eff:effective,used_down:used});
  await ready;
  const byClass=cls=>[...nodes].reverse().find(n=>n.attrs.class===cls);
  return [textOf(byClass('lbl')),byClass('m-totals').children.map(textOf)];
};
assert.deepEqual(await show(0,0,123),['∞Quota',['Used123','Quotaunlimited']]);
assert.deepEqual(await show(1,0,0),['1Used',['Left0','Used0','Quota0']]);
assert.deepEqual(await show(1,1,2*GB),['2Used',['Left0','Used'+2*GB,'Quota'+GB]]);
assert.deepEqual(await show(1,1,11*GB),['999%+Used',['Left0','Used'+11*GB,'Quota'+GB]]);
assert.deepEqual(await show(1,1,GB/2),['0.5Used',['Left'+GB/2,'Used'+GB/2,'Quota'+GB]]);
''')

    def test_android_only_offers_a_matching_download_and_waits_for_a_tap(self):
        self.run_js(r'''
const render = async (ua, files) => {
  navigator.userAgent = ua;
  nodes.length = 0;
  const i = pending.length, ready = renderHome();
  answer(i, {...member('a'),import:{vps2vpn:'app-link',clash:'clash-link'},client:{files,url:'installer.exe'}});
  await ready;
  assert.equal(autoOpenTried, false);
  assert.ok(nodes.some(n => n.attrs.href === 'clash-link'));
  return nodes.filter(n => n.tag === 'a').map(n => n.attrs.href).filter(Boolean);
};
const android = 'Linux Android 14 Mobile';
let links = await render(android, {windows:'installer.exe'});
assert.ok(links.includes('app-link'));
assert.ok(!links.includes('installer.exe'));
assert.ok(!nodes.some(n => n.tag === 'a' && textOf(n) === t('get_app')));
assert.ok(nodes.some(n => n.tag === 'details' && !n.attrs.open && textOf(n).includes(t('other_device'))));
links = await render(android, {android:'archive.zip'});
assert.ok(!links.includes('archive.zip'));
links = await render(android, {android:'app.apk',windows:'installer.exe'});
assert.ok(links.includes('app.apk') && !links.includes('installer.exe'));
for (const ua of [android+' MicroMessenger', android+' QQ/9', 'iPhone']) {
  links = await render(ua, {android:'app.apk'});
  assert.ok(!links.includes('app-link') && !links.includes('app.apk'));
  assert.ok(findButton(t('copy')));
}
''')

    def test_android_downloads_prefer_universal_and_label_split_apks(self):
        self.run_js(r'''
const render = async (apks, ua='Android') => {
  navigator.userAgent=ua;nodes.length=0;
  const ready=renderHome();
  answer(pending.length-1,{...member('a'),import:{vps2vpn:'app-link'},
    client:{files:{android:'a.apk',windows:'installer.exe'},android_apks:apks}});
  await ready;
  return nodes.filter(n=>n.tag==='a' && n.attrs.class==='muted m-download');
};
const split={armv7:'b.apk',arm64:'a.apk',amd64:'c.apk'};
let links=await render({...split,universal:'all.apk'});
assert.deepEqual(links.map(n=>n.attrs.href),['all.apk']);
assert.match(textOf(links[0]),/universal/i);
links=await render(split);
assert.deepEqual(links.map(n=>n.attrs.href),['a.apk','b.apk','c.apk']);
assert.match(textOf(links[0]),/64-bit ARM/);assert.match(textOf(links[1]),/32-bit ARM/);
assert.match(textOf(links[2]),/x86-64/);
L='zh';links=await render({armv7:'b.apk'});
assert.deepEqual(links.map(n=>n.attrs.href),['b.apk']);assert.match(textOf(links[0]),/32 位 ARM/);
assert.deepEqual(await render(split,'Android MicroMessenger'),[]);
assert.deepEqual(await render(split,'iPhone'),[]);
autoOpenTried=true;
assert.deepEqual((await render(split,'Windows')).map(n=>n.attrs.href),['installer.exe']);
''')

    def test_late_rotation_cannot_reveal_a_link_to_the_next_account(self):
        self.run_js(r'''
await showHome('account-a');
const rotation=await startRotation();
const out=findButton(t('logout')).onclick(), logoutRequest=pending.length-1;
answer(logoutRequest,{}); await out;
await showHome('account-b');
answer(rotation.request,{sub_url:'https://example.com/s/REDACTED-a',base:'/s/REDACTED-a/'});
await flush();
assert.equal(dialogs.length,0);
assert.deepEqual(copied,[]); assert.deepEqual(navigations,[]);
assert.equal(M.me.name,'account-b');
await rotation.done;
''')

    def test_follow_admin_label_tracks_the_confirmed_routing_switch(self):
        for language in ('zh', 'en'):
            with self.subTest(language=language):
                self.run_js(f"L='{language}';" + r'''
await showHome('member');
M.me.routing={switches:{tcp_first:{mine:true,admin:false}},lists:{},max:100};
routingPanel();
const group=nodes.find(n=>n.attrs.role==='group' && n.attrs['aria-label']===t('rt_tcp_first'));
const [follow,on,off]=group.children;
for (const b of group.children) b.setAttribute=(k,v)=>{b.attrs[k]=v;};
const draft=nodes.filter(n=>n.tag==='textarea').at(-1);
draft.value='unfinished';
const labels=L==='zh' ? ['跟随管理员（关）','跟随管理员（开）'] : ['Admin’s choice (Off)','Admin’s choice (On)'];
assert.equal(textOf(follow),labels[0]);
const save=follow.onclick();
answer(pending.length-1,{routing:{switches:{tcp_first:{mine:null,admin:true}}}});
await save;
assert.equal(textOf(follow),labels[1]);
assert.equal(follow.attrs['aria-pressed'],'true');
const failed=off.onclick();
pending.at(-1).reject(Error('offline')); await failed;
assert.equal(textOf(follow),labels[1]);
assert.equal(follow.attrs['aria-pressed'],'true');
const retry=on.onclick();
answer(pending.length-1,{routing:{switches:{tcp_first:{mine:true,admin:false}}}});
await retry;
assert.equal(textOf(follow),labels[0]);
assert.equal(on.attrs['aria-pressed'],'true');
assert.equal(draft.value,'unfinished');
''')

    def test_routing_switches_follow_an_invite_refresh_independently(self):
        self.run_js(r'''
M.hello.invites=true;
const data=(tcp,ads)=>({...member('member'),routing:{max:100,lists:{},switches:{
  tcp_first:{mine:tcp,admin:false},block_ads:{mine:ads,admin:false}}}});
const row=k=>[...nodes].reverse().find(n=>n.attrs['aria-label']===t('rt_'+k)).children;
const ready=renderHome();answer(0,data(false,false));await ready;
const tcp=row('tcp_first')[1].onclick(), first=pending.length-1;
const ads=row('block_ads')[1].onclick(), second=pending.length-1;
const invite=findButton(t('make')).onclick();
answer(pending.length-1,{code:'EXAMPLE'});await flush();
assert.equal(pending.at(-1).url,'api/me');answer(pending.length-1,data(false,false));await invite;
assert.ok(row('tcp_first').every(b=>b.disabled));assert.ok(row('block_ads').every(b=>b.disabled));
const count=pending.length;await row('tcp_first')[1].onclick();assert.equal(pending.length,count);
answer(second,{routing:data(false,true).routing});await ads;await flush();
assert.equal(row('block_ads')[1].attrs['aria-pressed'],'true');
assert.ok(row('tcp_first').every(b=>b.disabled));assert.ok(row('block_ads').every(b=>!b.disabled));
answer(first,{routing:data(true,false).routing});await tcp;await flush();
assert.equal(row('tcp_first')[1].attrs['aria-pressed'],'true');
assert.equal(row('block_ads')[1].attrs['aria-pressed'],'true');
const retry=row('tcp_first')[2].onclick();assert.equal(pending.length,count+1);
answer(pending.length-1,{routing:data(false,true).routing});await retry;
assert.equal(row('tcp_first')[2].attrs['aria-pressed'],'true');
''')

    def test_switch_failure_on_a_refreshed_page_and_late_replies_after_account_changes(self):
        self.run_js(r'''
const data=suffix=>({...member('member'),sub_url:'https://example.com/s/'+suffix,
  routing:{max:100,lists:{},switches:{tcp_first:{mine:false,admin:false}}}});
const row=()=>[...nodes].reverse().find(n=>n.attrs['aria-label']===t('rt_tcp_first')).children;
const show=async suffix=>{const p=renderHome();answer(pending.length-1,data(suffix));await p;};
await show('a');
const failed=row()[1].onclick(), first=pending.length-1;
await show('a');pending[first].reject(Error('offline'));await failed;await flush();
assert.equal(row()[2].attrs['aria-pressed'],'true');assert.ok(row().every(b=>!b.disabled));
assert.deepEqual(notices,[['network failed','err']]);
const retry=row()[1].onclick(), second=pending.length-1;
await show('b');assert.ok(row().every(b=>!b.disabled));
const changed={routing:{switches:{tcp_first:{mine:true,admin:true}}}};
answer(second,changed);await retry;await flush();
assert.equal(row()[2].attrs['aria-pressed'],'true');assert.equal(notices.length,1);
const leaving=row()[1].onclick(), third=pending.length-1;
const out=findButton(t('logout')).onclick();answer(pending.length-1,{});await out;
await show('b');answer(third,changed);await leaving;await flush();
assert.equal(row()[2].attrs['aria-pressed'],'true');assert.ok(row().every(b=>!b.disabled));
assert.equal(notices.length,1);
''')

    def test_rotation_is_rejected_as_soon_as_sign_out_starts(self):
        self.run_js(r'''
await showHome('account-a');
const rotation=await startRotation();
const out=findButton(t('logout')).onclick(), logoutRequest=pending.length-1;
answer(rotation.request,{sub_url:'https://example.com/s/REDACTED-a',base:'/s/REDACTED-a/'});
await flush();
assert.equal(dialogs.length,0); assert.deepEqual(navigations,[]);
answer(logoutRequest,{}); await out; await rotation.done;
assert.equal(M.me,null);
''')

    def test_same_account_after_sign_in_is_a_new_session(self):
        self.run_js(r'''
await showHome('account-a');
const rotation=await startRotation();
renderLogin(); await showHome('account-b');
renderLogin(); await showHome('account-a');
answer(rotation.request,{sub_url:'https://example.com/s/REDACTED-old-a',base:'/s/REDACTED-old-a/'});
await flush();
assert.equal(dialogs.length,0); assert.deepEqual(copied,[]); assert.deepEqual(navigations,[]);
assert.equal(M.me.name,'account-a'); await rotation.done;
''')

    def test_confirmation_cannot_dispatch_under_a_new_session(self):
        self.run_js(r'''
await showHome('account-a');
const rotating=findButton(t('rotate')).onclick();
renderLogin(); await showHome('account-b');
const count=pending.length;
confirmations.at(-1).resolve(true); await flush();
assert.equal(pending.length,count,'old confirmation must not post with the new cookie');
await rotating;
''')

    def test_rotated_link_dialog_cannot_copy_or_navigate_after_session_change(self):
        self.run_js(r'''
M.hello.mode='link'; await showHome('account-a');
dialogWait=deferred();
const rotation=await startRotation();
answer(rotation.request,{sub_url:'https://example.com/s/REDACTED-new',base:'/s/REDACTED-new/'});
await flush(); assert.equal(dialogs.length,1);
renderLogin(); M.hello.mode='login'; await showHome('account-b');
dialogWait.resolve(true); await flush();
assert.deepEqual(copied,[]); assert.deepEqual(navigations,[]); assert.deepEqual(notices,[]);
await rotation.done;
''')

    def test_current_link_rotation_survives_an_ordinary_home_refresh(self):
        self.run_js(r'''
M.hello.mode='link'; await showHome('account-a'); dialogValue=true;
const rotation=await startRotation();
await showHome('account-a');
answer(rotation.request,{sub_url:'https://example.com/s/REDACTED-new',base:'/s/REDACTED-new/'});
await rotation.done;
assert.equal(dialogs.length,1); assert.ok(dialogs[0].text.replace(/\u200b/g,'').includes('REDACTED-new'));
assert.deepEqual(copied,['https://example.com/s/REDACTED-new']);
assert.deepEqual(navigations,['/s/REDACTED-new/']);
''')

    def test_current_cookie_rotation_refreshes_the_current_member(self):
        self.run_js(r'''
await showHome('account-a');
const rotation=await startRotation();
answer(rotation.request,{sub_url:'https://example.com/s/REDACTED-new',base:''});
await flush(); assert.equal(dialogs.length,1);
assert.equal(pending.at(-1).url,'api/me');
answer(pending.length-1,member('account-a')); await rotation.done;
assert.equal(M.me.name,'account-a'); assert.deepEqual(navigations,[]);
''')

    def test_void_codes_remain_revocable_but_cannot_be_shared(self):
        self.run_js(r'''
await showHome('member');
const invite={id:1,status:'unused',quota_gb:1,uses:0,max_uses:1,used_by:[],register_url:'/register'};
M.me.invites=[{...invite,void:true}];
const list=invList();
assert.ok(textOf(list).includes(t('st_void')));
assert.ok(findButton(t('revoke')));
const share=()=>nodes.find(n=>n.tag==='button' && n.firstChild==='link');
assert.equal(share(),undefined);
M.me.invites=[invite]; invList();
await share().onclick();
assert.deepEqual(copied,['/register']);
''')

    def test_routing_reply_does_not_overwrite_a_new_draft(self):
        self.run_js(r'''
await showHome('member');
M.me.routing={switches:{},lists:{block:[],direct:[],proxy:[]},max:100};
routingPanel();
const [block,direct,proxy]=nodes.filter(n=>n.tag==='textarea').slice(-3);
block.value='FIRST.example';direct.value='SECOND.example';proxy.value='';
const save=findButton(t('rt_save')), first=save.onclick();
assert.equal(save.disabled,true);
direct.value='new.example';
answer(pending.length-1,{routing:{lists:{block:['first.example'],direct:['second.example'],proxy:[]}}});
await first;
assert.equal(block.value,'first.example');assert.equal(direct.value,'new.example');
assert.deepEqual(M.me.routing.lists.direct,['second.example']);
assert.equal(notices.at(-1)[0],t('rt_pending'));assert.equal(save.disabled,false);
const retry=save.onclick();
assert.equal(JSON.parse(pending.at(-1).opt.body).lists.direct,'new.example');
pending.at(-1).reject(Error('offline'));await retry;
assert.equal(save.disabled,false);assert.equal(direct.value,'new.example');
const last=save.onclick();
answer(pending.length-1,{routing:{lists:{block:['first.example'],direct:['new.example'],proxy:[]}}});
await last;
assert.equal(notices.at(-1)[0],t('rt_saved'));
assert.deepEqual(M.me.routing.lists.direct,['new.example']);
''')

    def test_saving_one_list_keeps_another_pages_rules_and_explicit_clears(self):
        self.run_js(r'''
await showHome('member');
M.me.routing={switches:{},lists:{block:['old.example'],direct:[],proxy:['previous.example']},max:100};
routingPanel();
const [block,direct,proxy]=nodes.filter(n=>n.tag==='textarea').slice(-3);
const save=findButton(t('rt_save'));
block.value='';block.oninput();
const saving=save.onclick();
const patch=JSON.parse(pending.at(-1).opt.body).lists;
assert.deepEqual(patch,{block:''});
// The other tab updated proxy before this save reached the server. Keep that value,
// and also keep a new direct draft typed while this reply was in flight.
direct.value='later.example';direct.oninput();
answer(pending.length-1,{routing:{lists:{block:[],direct:[],proxy:['remote.example']}}});
await saving;
assert.equal(proxy.value,'remote.example');assert.equal(block.value,'');
assert.equal(direct.value,'later.example');assert.deepEqual(M.routingDraft,{direct:'later.example'});
const next=save.onclick();
assert.deepEqual(JSON.parse(pending.at(-1).opt.body).lists,{direct:'later.example'});
answer(pending.length-1,{routing:{lists:{block:[],direct:['later.example'],proxy:['remote.example']}}});
await next;
const count=pending.length;await save.onclick();assert.equal(pending.length,count);
''')

    def test_a_late_receipt_does_not_turn_a_refreshed_list_into_a_draft(self):
        self.run_js(r'''
const data=(block,proxy)=>({...member('member'),routing:{switches:{},max:100,
  lists:{block:[block],direct:[],proxy:[proxy]}}});
const show=async data=>{const p=renderHome();answer(pending.length-1,data);await p;};
await show(data('old.example','first.example'));
const block=nodes.filter(n=>n.tag==='textarea').at(-3);
block.value='saved.example';block.oninput();
const saving=findButton(t('rt_save')).onclick(), request=pending.length-1;
// A separate tab has since edited proxy. A refresh sees its newer value before
// the original write's delayed receipt arrives.
await show(data('saved.example','new.example'));
answer(request,data('saved.example','first.example'));await saving;await flush();
assert.deepEqual(M.me.routing.lists.proxy,['new.example']);
assert.deepEqual(M.routingDraft,{});
const count=pending.length;await findButton(t('rt_save')).onclick();assert.equal(pending.length,count);
''')

    def test_reverting_a_submitted_rule_survives_an_invite_refresh(self):
        self.run_js(r'''
M.hello.invites=true;
const data=rule=>({...member('member'),routing:{switches:{},max:100,
  lists:{block:[rule],direct:[],proxy:[]}}});
const ready=renderHome();answer(0,data('before.example'));await ready;
const inputs=()=>nodes.filter(n=>n.tag==='textarea').slice(-3);
const hint=()=>[...nodes].reverse().find(n=>n.attrs.role==='status' && textOf(n)===t('rt_unsaved'));
const [block]=inputs(), edit=text=>{block.value=text;block.oninput();};
edit('submitted.example');
const saving=findButton(t('rt_save')).onclick(), request=pending.length-1;
edit('before.example');
const invite=findButton(t('make')).onclick();
answer(pending.length-1,{code:'EXAMPLE'});await flush();
assert.equal(pending.at(-1).url,'api/me');answer(pending.length-1,data('submitted.example'));await invite;
answer(request,{routing:data('submitted.example').routing});await saving;
assert.equal(inputs()[0].value,'before.example');assert.equal(hint().hidden,false);
assert.deepEqual(M.me.routing.lists.block,['submitted.example']);
const retry=findButton(t('rt_save')).onclick();
assert.equal(JSON.parse(pending.at(-1).opt.body).lists.block,'before.example');
answer(pending.length-1,{routing:data('before.example').routing});await retry;
assert.equal(hint().hidden,true);
''')

    def test_an_invite_refresh_that_reads_old_rules_cannot_consume_a_revert(self):
        self.run_js(r'''
M.hello.invites=true;
const data=rule=>({...member('member'),routing:{switches:{},max:100,
  lists:{block:[rule],direct:[],proxy:[]}}});
const ready=renderHome();answer(0,data('before.example'));await ready;
const block=()=>nodes.filter(n=>n.tag==='textarea').at(-3);
const hint=()=>[...nodes].reverse().find(n=>n.attrs.role==='status' && textOf(n)===t('rt_unsaved'));
const edit=text=>{block().value=text;block().oninput();};
edit('submitted.example');
const saving=findButton(t('rt_save')).onclick(), request=pending.length-1;
edit('before.example');
const invite=findButton(t('make')).onclick();
answer(pending.length-1,{code:'EXAMPLE'});await flush();
assert.equal(pending.at(-1).url,'api/me');answer(pending.length-1,data('before.example'));await invite;
assert.equal(hint().hidden,false);
const save=findButton(t('rt_save')), count=pending.length;
assert.equal(save.disabled,true);await save.onclick();assert.equal(pending.length,count);
answer(request,{routing:data('submitted.example').routing});await saving;await flush();
assert.equal(save.disabled,false);
assert.deepEqual(M.me.routing.lists.block,['submitted.example']);
const again=renderHome();answer(pending.length-1,data('submitted.example'));await again;
assert.equal(block().value,'before.example');assert.equal(hint().hidden,false);
''')

    def test_an_old_routing_save_cannot_reach_a_different_subscription(self):
        self.run_js(r'''
const show=async suffix=>{
  const ready=renderHome();
  answer(pending.length-1,{...member('member'),sub_url:'https://example.com/s/'+suffix,
    routing:{switches:{},max:100,lists:{block:[],direct:[],proxy:[]}}});await ready;
};
await show('first');
const block=nodes.filter(n=>n.tag==='textarea').at(-3);
block.value='private.example';block.oninput();
const saving=findButton(t('rt_save')).onclick(), request=pending.length-1;
await show('second');
answer(request,{routing:{lists:{block:['private.example'],direct:[],proxy:[]}}});await saving;await flush();
assert.deepEqual(M.me.routing.lists.block,[]);assert.deepEqual(M.routingDraft,{});
assert.equal(nodes.filter(n=>n.tag==='textarea').at(-3).value,'');
assert.ok(!findButton(t('rt_save')).disabled);assert.deepEqual(notices,[]);
''')

    def test_revert_is_clean_again_if_the_save_is_rejected(self):
        self.run_js(r'''
await showHome('member');
M.me.routing={switches:{},lists:{block:[],direct:[],proxy:[]},max:100};
routingPanel();
const block=nodes.filter(n=>n.tag==='textarea').at(-3);
const hint=nodes.find(n=>n.attrs.role==='status' && textOf(n)===t('rt_unsaved'));
block.value='new.example';block.oninput();
const saving=findButton(t('rt_save')).onclick();
block.value='';block.oninput();assert.equal(hint.hidden,false);
answer(pending.length-1,{error:'invalid rule'},400);await saving;
assert.equal(block.value,'');assert.equal(hint.hidden,true);
assert.deepEqual(M.routingDraft,{});
''')

    def test_invite_refresh_preserves_only_edited_rules_for_the_same_member(self):
        self.run_js(r'''
M.hello.invites=true;
const data=(name,proxy)=>({...member(name),routing:{switches:{},max:100,
  lists:{block:['old.example'],direct:[],proxy:[proxy]}}});
const show=async name=>{const ready=renderHome();answer(pending.length-1,data(name,'remote.example'));await ready;};
const inputs=()=>nodes.filter(n=>n.tag==='textarea').slice(-3);
const edit=(field,text)=>{field.value=text;field.oninput?.();};
await show('member');
const [block,direct]=inputs();
edit(block,'');edit(direct,'draft.example');
const making=findButton(t('make')).onclick();
answer(pending.length-1,{code:'EXAMPLE'});await flush();
assert.equal(pending.at(-1).url,'api/me');
edit(direct,'latest.example');
answer(pending.length-1,data('member','new.example'));await making;
assert.deepEqual(inputs().map(n=>n.value),['','latest.example','new.example']);
const hint=()=>[...nodes].reverse().find(n=>n.attrs.role==='status' && textOf(n)===t('rt_unsaved'));
assert.equal(hint().hidden,false);
const saving=findButton(t('rt_save')).onclick();
answer(pending.length-1,{routing:{lists:{block:[],direct:['latest.example'],proxy:['new.example']}}});
await saving;assert.equal(hint().hidden,true);
await show('member');
assert.deepEqual(inputs().map(n=>n.value),['old.example','','remote.example']);
edit(inputs()[1],'private.example');
await show('another');
assert.equal(inputs()[1].value,'');
edit(inputs()[1],'discard.example');renderLogin();await show('another');
assert.equal(inputs()[1].value,'');
''')

    def test_late_invite_cannot_copy_or_refresh_a_new_account(self):
        self.run_js(r'''
await showHome('account-a'); invitesPanel();
const invite=findButton(t('make')).onclick(), request=pending.length-1;
renderLogin(); await showHome('account-b'); const count=pending.length;
answer(request,{code:'REDACTED',register_url:'https://example.com/member/#register=REDACTED'});
await flush();
assert.deepEqual(copied,[]); assert.equal(pending.length,count); assert.deepEqual(notices,[]);
await invite;
''')

    def test_denied_clipboard_cannot_reopen_an_old_invite(self):
        self.run_js(r'''
await showHome('account-a'); invitesPanel(); clipboardWait=deferred();
const invite=findButton(t('make')).onclick(), request=pending.length-1;
answer(request,{code:'REDACTED',register_url:'https://example.com/member/#register=REDACTED'});
await flush(); assert.equal(copied.length,1,'the clipboard was requested while the original owner was current');
renderLogin(); await showHome('account-b'); const count=pending.length;
clipboardWait.reject(Error('permission denied')); await flush();
assert.equal(dialogs.length,0); assert.equal(pending.length,count); assert.deepEqual(notices,[]);
await invite;
''')

    def test_current_clipboard_failure_keeps_the_manual_copy_fallback(self):
        self.run_js(r'''
await showHome('account-a'); clipboardWait=deferred(); dialogValue=null;   // the person closes the dialog
const copy=findButton(t('copy')).onclick();
clipboardWait.reject(Error('permission denied')); await copy;
assert.equal(dialogs.length,1); assert.equal(dialogs[0].value,'https://example.com/s/REDACTED');
assert.deepEqual(notices,[],'nothing was copied, so nothing says it was');
// the dialog has a real copy button: it copies inside the click, and stays open with a reason when that fails
const area={value:dialogs[0].value,focus(){},select(){},setSelectionRange(){}};
assert.equal(dialogs[0].confirm,'Copy it');
assert.equal(dialogs[0].onok(area),'no luck'); oldCopy=true; assert.equal(dialogs[0].onok(area),'');
''')

    def test_copy_works_without_the_clipboard_api(self):
        # plain HTTP has no navigator.clipboard at all; some in-app browsers have it and refuse
        self.run_js(r'''
await showHome('account-a'); oldCopy=true; const url='https://example.com/s/REDACTED';
delete navigator.clipboard;
await findButton(t('copy')).onclick();
assert.deepEqual(commands,[['copy','page',url]]); assert.equal(dialogs.length,0); assert.equal(notices.length,1);
// everything outside an open modal dialog is inert: the field has to go inside it
openDialogs=[{append(node) {node.box='dialog';}}];
await copyText(url,'link');
assert.deepEqual(commands[1],['copy','dialog',url]); assert.equal(notices.length,2);
assert.ok(nodes.filter(n=>n.attrs.class==='copy-src').every(n=>n.gone),'no field is left on the page');
''')

    def test_an_app_link_that_opens_nothing_says_so(self):
        self.run_js(r'''
let timer=null; globalThis.setTimeout=(f,ms)=>{timer={f,ms};return 1;}; globalThis.clearTimeout=()=>{timer=null;};
Object.assign(KT,{miss:'not installed',miss_sr:'Apple only',miss_copy:'Copy the link'});
let shown=null, copies=0; const click=appLinks(()=>copies++);
const press=(protocol)=>{const a={protocol,closest:()=>null,after(n) {shown=n;}};click({target:{closest:()=>a}});};
press('https:'); assert.equal(timer,null,'ordinary links are left alone');
press('clash:'); assert.equal(timer.ms,2000); timer.f();
assert.match(textOf(shown),/^not installed/); findButton('Copy the link').onclick(); assert.equal(copies,1);
document.hidden=true; heard.visibilitychange.forEach(f=>f()); assert.equal(shown.gone,true,'the app opened after all');
document.hidden=false; press('clash:'); document.hidden=true; heard.visibilitychange.forEach(f=>f());
assert.equal(timer,null,'the app opened: nothing to say'); document.hidden=false;
press('shadowrocket:'); timer.f(); assert.match(textOf(shown),/^Apple only/);
navigator.userAgent='Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Mobile/15E148';
press('shadowrocket:'); assert.equal(timer.ms,2000); timer.f(); assert.match(textOf(shown),/^not installed/);
''')

    def test_feedback_retry_keeps_the_submission_id_and_preserves_new_text(self):
        self.run_js(r"""
await showHome('member');
M.me.features={feedback_receipts:true,feedback_seen_versions:true};
const panel=feedbackPanel(), old=pending.length-1;
assert.equal(pending[old].url,'api/feedback?peek=1');
const area=nodes.find(n=>n.tag==='textarea' && n.attrs['aria-label']===t('fb')), send=findButton(t('fb_send'));
area.value='first';
const a=send.onclick(), i=pending.length-1;
const first=JSON.parse(pending[i].opt.body);
assert.match(first.request_id,/^[0-9a-f-]{36}$/);
pending[i].reject(Error('lost response')); await a;
assert.equal(area.value,'first'); assert.equal(send.disabled,false);
const b=send.onclick(), j=pending.length-1;
assert.equal(JSON.parse(pending[j].opt.body).request_id,first.request_id);
area.value='new text'; answer(j,{id:1,ok:true}); await b;
assert.equal(area.value,'new text');
answer(pending.length-1,{items:[{id:1,text:'new result',created_at:2}]}); await flush();
answer(old,{items:[{id:2,text:'late result',created_at:1}]}); await flush();
assert.match(textOf(panel),/new result/); assert.doesNotMatch(textOf(panel),/late result/);
const c=send.onclick(), k=pending.length-1;
assert.notEqual(JSON.parse(pending[k].opt.body).request_id,first.request_id);
answer(k,{id:3,ok:true}); await c; assert.equal(area.value,'');
""")

    def test_feedback_counts_code_points_without_cutting_pasted_text(self):
        self.run_js(r"""
await showHome('member');
feedbackPanel();
const area=nodes.find(n=>n.tag==='textarea' && n.attrs['aria-label']===t('fb')), send=findButton(t('fb_send'));
assert.equal(area.attrs.maxlength,undefined);
const edit=value=>{area.value=value;area.oninput();};
edit('  '); assert.ok(send.disabled);
edit('e\u0301'.repeat(500)); assert.ok(!send.disabled);
const full='字'.repeat(999)+'🙂';
edit(full+'a'); assert.ok(send.disabled); assert.equal(area.value,full+'a');
const n=pending.length; await send.onclick(); assert.equal(pending.length,n);
edit(full); assert.ok(!send.disabled);
const action=send.onclick(); assert.equal(JSON.parse(pending[n].opt.body).text,full);
edit('new'); assert.ok(send.disabled); await send.onclick(); assert.equal(pending.length,n+1);
edit(full+'!'); answer(n,{ok:true,id:2}); await action;
assert.ok(send.disabled); assert.equal(area.value,full+'!');
""")

    def test_only_visible_current_replies_are_acknowledged_by_version(self):
        self.run_js(r"""
const observers=[];
globalThis.IntersectionObserver=class {
  constructor(cb){this.cb=cb;this.targets=[];observers.push(this);}
  observe(el){this.targets.push(el);}
  disconnect(){this.disconnected=true;}
  unobserve(el){this.targets=this.targets.filter(t=>t!==el);}
};
document.addEventListener=()=>{}; document.removeEventListener=()=>{};
await showHome('member');
M.me.features={feedback_receipts:true,feedback_seen_versions:true};
M.me.feedback_unread=2;
feedbackPanel();
const list=pending.length-1;
answer(list,{items:[1,2,3].map(id=>({id,answer:'answer '+id,answered_at:id*100,unread:id!==3}))});
await flush(); const o=observers.at(-1);
assert.equal(o.targets.length,2);
const show=target=>o.cb([{target,isIntersecting:true,intersectionRatio:1}]);
const [one,two]=o.targets;
document.hidden=true; show(one); await flush();
assert.equal(pending.length,list+1);
document.hidden=false; show(one); await flush();
assert.equal(pending.at(-1).url,'api/feedback/seen');
assert.deepEqual(JSON.parse(pending.at(-1).opt.body),{ids:[{id:1,answered_at:100}]});
pending.at(-1).reject(Error('offline')); await flush();
findButton(t('retry')).onclick(); await flush();
assert.deepEqual(JSON.parse(pending.at(-1).opt.body),{ids:[{id:1,answered_at:100}]});
answer(pending.length-1,{ok:true,marked:1}); await flush();
assert.equal(M.me.feedback_unread,1);
const n=pending.length; renderLogin(); show(two); await flush();
assert.equal(pending.length,n); assert.equal(o.disconnected,true);
""")

    def test_lists_retry_in_place_and_old_retries_are_inert(self):
        self.run_js(r"""
await showHome('member');
M.me.features={feedback_receipts:true,feedback_seen_versions:true};
for(const [build,path,empty] of [[devicesPanel,'api/devices',{devices:[]}],[feedbackPanel,'api/feedback?peek=1',{items:[]}]]) {
  const box=build(), i=pending.length-1;
  pending[i].reject(Error('offline')); await flush();
  assert.ok(textOf(box).includes(t('retry')));
  const retry=findButton(t('retry'));
  retry.onclick(); await flush();
  assert.equal(pending.length,i+2); assert.equal(pending.at(-1).url,path);
  answer(i+1,empty); await flush(); assert.ok(!textOf(box).includes(t('retry')));
  const n=pending.length; ++M.viewSeq; retry.onclick(); await flush(); assert.equal(pending.length,n);
}
""")

    def test_old_quota_request_does_not_replace_the_new_dashboard(self):
        self.run_js(r'''
await showHome('account-a'); requestsPanel();
const sending=findButton(t('send')).onclick(), request=pending.length-1;
renderLogin(); await showHome('account-b'); const count=pending.length;
answer(request,{}); await flush();
assert.equal(pending.length,count); assert.deepEqual(notices,[]); assert.equal(M.me.name,'account-b');
await sending;
''')

    def test_current_and_stale_unauthorized_replies_keep_their_original_scope(self):
        self.run_js(r'''
await showHome('account-a');
const old=api('devices').catch(e=>e), request=pending.length-1;
renderLogin(); await showHome('account-b');
answer(request,{error:'login required'},401); await old;
assert.equal(M.me.name,'account-b');
const fresh=api('devices').catch(e=>e), currentRequest=pending.length-1;
answer(currentRequest,{error:'login required'},401); const error=await fresh;
assert.equal(error.message,'login'); assert.equal(M.me,null);
''')

    def test_logout_network_failure_restores_working_current_controls(self):
        self.run_js(r'''
await showHome('account-a');
const out=findButton(t('logout')).onclick(), request=pending.length-1;
pending[request].reject(Error('network down')); await flush();
assert.equal(pending.at(-1).url,'api/me');
answer(pending.length-1,member('account-a')); await out;
const again=findButton(t('logout')).onclick();
assert.equal(pending.at(-1).url,'api/logout');
answer(pending.length-1,{}); await again; assert.equal(M.me,null);
''')

    def test_invite_total_and_limits_follow_edits_and_pending_saves(self):
        self.run_js(r'''
await showHome('member');
M.me.capacity = 0.3004;
const panelNode = invitesPanel(), submit = findButton(t('make'));
const [gb,uses,days] = nodes.filter(n=>n.attrs.type==='number').slice(-3);
const status = nodes.find(n=>n.attrs.role==='status');
const edit = (field,value) => {field.value=value;field.oninput();};
assert.equal(gb.attrs.step,'any');
assert.equal(submit.disabled,false);
edit(gb,'0.1'); edit(uses,'3');
assert.match(textOf(status),/0[.]3 GB/);
assert.equal(submit.disabled,false);
const count = pending.length;
for(const [field,value] of [[gb,'0.1002'],[uses,'3.5'],[uses,'21'],[days,'31'],[days,'0'],[gb,'']]){
  const old=field.value; edit(field,value);
  assert.equal(submit.disabled,true);
  await submit.onclick(); assert.equal(pending.length,count);
  edit(field,old);
}
const saving = submit.onclick();
assert.equal(pending.length,count+1);
edit(uses,'2'); assert.equal(submit.disabled,true);
await submit.onclick(); assert.equal(pending.length,count+1);
pending.at(-1).reject(Error('offline'));await saving;
assert.equal(submit.disabled,false);
assert.equal(uses.value,'2');
M.me.invite_limit_reached=true;
assert.ok(textOf(invitesPanel()).includes(t('share_limit')));
M.me.invite_limit_reached=false; M.me.capacity=0.0996;
assert.ok(textOf(invitesPanel()).includes(t('share_none')));
''')
