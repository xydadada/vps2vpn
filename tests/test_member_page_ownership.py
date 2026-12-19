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
let KT = {net:'network failed',failed:'failed',copied:'Copied · ',manual:'Copy it manually',manual_tip:'Copy',ok:'OK'};
const navigator = {language:'en',userAgent:'',clipboard:{writeText(text) {copied.push(text);return clipboardWait ? clipboardWait.promise : Promise.resolve();}}};
const textOf = n => n == null ? '' : typeof n !== 'object' ? String(n) : (n.textContent || '') + (n.children || []).map(textOf).join('');
const h = (tag, attrs, ...children) => {
  const node = {tag,attrs:attrs || {},children:children.flat().filter(x=>x!=null && x!==false),value:attrs?.value || '',
    focus() {},replaceChildren(...kids) {this.children=kids.flat();},append(...kids) {this.children.push(...kids);}};
  for (const [key,value] of Object.entries(attrs || {})) if (key.startsWith('on')) node[key]=value;
  node.firstChild=node.children[0]; nodes.push(node); return node;
};
const document = {documentElement:{lang:''},body:{replaceChildren(node) {frames.push(node);}}};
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
await showHome('account-a'); clipboardWait=deferred();
const copy=findButton(t('copy')).onclick();
clipboardWait.reject(Error('permission denied')); await copy;
assert.equal(dialogs.length,1); assert.equal(dialogs[0].value,'https://example.com/s/REDACTED');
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
