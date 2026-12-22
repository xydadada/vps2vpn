"""Exercise real panel callbacks across visits, sessions and reordered requests."""
from pathlib import Path
import shutil
import subprocess
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / 'vps2vpn/static/app.js').read_text(encoding='utf-8')


def section(start, end):
    at = SOURCE.index(start)
    return SOURCE[at:SOURCE.index(end, at)]


OWNER = section('function pageCurrent(', 'async function saveSettings(')
DRAW = {
    'members': section('async function drawMembers()', '/* ---------------- servers:'),
    'servers': section('async function drawServers()', '/* ---------------- monitor:'),
    'monitor': section('async function drawMonitor()', '/* ---------------- settings'),
}
CALLBACKS = {
    'users': (section('const FILTERS =', 'function usageBar('), "bulk('disable')"),
    'feedback': ('const drafts=new Map();\n' + section('  const fbAct =', '  const fbDetail ='), "fbAct({id:1},'done')"),
    'servers': ('const add={},code={value:"REDACTED"},name={value:"REDACTED"};\n' +
                section('  add.onclick =', '  const act = async (btn, id,'), 'add.onclick()'),
    'monitor': ('const scan={};\n' + section('  scan.onclick =', '  const sep ='), 'scan.onclick()'),
    'settings': ('const saveBtn={},inputs=[{dataset:{k:"reality_enabled"},type:"checkbox",checked:true}];\n' +
                 section('  const formValue = el =>', "  $('view').replaceChildren(h('section', {class: 'page'},\n    panel(t('s_proto')"), 'saveBtn.onclick()'),
    'system': ('const tgOffBtn={};\n' + section('  tgOffBtn.onclick =', '  const tgConnBtn ='), 'tgOffBtn.onclick()'),
}


def scope(page):
    if page == 'users':
        return ''
    name = 'draw' + page.title()
    start = SOURCE.index('function ' + name + '(')
    end = SOURCE.index('  const d =' if page == 'system' else '  const s =', start)
    return SOURCE[SOURCE.index('\n', start) + 1:end]


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class PanelPageOwnership(unittest.TestCase):
    def run_js(self, code):
        result = subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done', 'the awaited scenario must finish')

    def test_invite_actions_match_whether_the_code_can_be_used(self):
        self.run_js('''
const assert=require('node:assert/strict');
const h=(tag,attrs,...children)=>({tag,attrs,children:children.filter(Boolean)});
const icon=k=>k,t=k=>k,chip=(kind,label)=>({kind,label}),fmt={time:String};
const inv={invites:[{status:'unused',void:true},{status:'unused'},{status:'revoked'}].map(
  i=>({...i,used_by:[],kind:'member',quota_gb:1}))};
''' + section('  const invRows =', '  const cb =') + '''
const [blocked,live,revoked]=invRows.map(row=>row.children.at(-1).children);
assert.deepEqual(blocked[0],{kind:'bad',label:'st_void'});
assert.equal(blocked.length,2);assert.deepEqual(blocked[1].children,['revoke']);
assert.equal(live[0].label,'st_unused');assert.equal(live[1].attrs.title,'copy_link');
assert.equal(revoked.length,1);assert.equal(revoked[0].label,'st_revoked');
process.stdout.write('done');
''')

    def callback_script(self, page, body):
        callback, invoke = CALLBACKS[page]
        prelude = '''
const assert=require('node:assert/strict');
const S={view:PAGE,viewSeq:1,pageSeq:0,sessionSeq:1,data:{settings:{},users:[{id:1}]},q:'',sel:new Set([1])};
let view={querySelector:()=>null},drawings=0,loads=0,L='en';
const $=id=>id==='view'?view:null;
const pending=[],api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
const errors=[],load=()=>{loads++;return new Promise(resolve=>pending.push({resolve}));};
const toast=()=>{},err=e=>errors.push(e),updateReqBadges=()=>{},t=k=>k;
const renderShell=async()=>{drawings++;};
const NAME=()=>{drawings++;};
const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
'''.replace('PAGE', repr(page)).replace('NAME', 'draw' + page.title())
        # The scope contains a top-level early return in production; keep it in a function.
        return prelude + OWNER + '\n(async()=>{\n' + scope(page) + callback + '\n' + body.replace('INVOKE', invoke) + '\n})().catch(e=>{console.error(e);process.exit(1);});'

    def test_late_mutations_cannot_replace_a_new_visit_session_or_render(self):
        transitions = {
            'other page': "S.view='home';S.viewSeq++;",
            'A to B to A': 'S.viewSeq+=2;',
            'new session': 'S.sessionSeq++;',
            'new DOM': 'view={};',
            'same-page render': 'pageCurrent(S.view,true);',
            'closed shell': 'view=null;',
        }
        for page in CALLBACKS:
            for name, transition in transitions.items():
                for stage in (('mutation',) if page == 'monitor' else ('mutation', 'reload')):
                    with self.subTest(page=page, transition=name, stage=stage):
                        script = '''
const action=INVOKE; await settle();
assert.equal(pending.length,1,'the mutation is waiting');
BEFORE
TRANSITION
pending.at(-1).resolve({done:1}); await settle();
if (pending.length > 1) pending[1].resolve({});
await action; await settle();
assert.equal(drawings,EXPECTED,'only a current user list may refresh across visits');
assert.deepEqual(errors,[]);
process.stdout.write('done');
'''
                        before = '' if stage == 'mutation' else 'pending[0].resolve({ok:true});await settle();assert.equal(loads,1);'
                        refresh_list = page == 'users' and name in ('A to B to A', 'same-page render')
                        script = script.replace('EXPECTED', str(int(refresh_list)))
                        self.run_js(self.callback_script(page, script.replace('BEFORE', before).replace('TRANSITION', transition)))

    def test_bulk_grant_stays_locked_across_visits_until_balances_arrive(self):
        self.run_js(self.callback_script('users', '''
const modal=async()=>5,t=k=>k.startsWith('q_')?()=>k:k;
const grant=()=>bulk('add_extra');
const first=grant();await settle();
S.viewSeq+=2;
await grant();
assert.equal(pending.length,1,'a second visit must not repeat the pending write');
pending[0].resolve({done:1});await settle();
assert.equal(pending.length,2,'reload the balance after leaving and returning');
S.viewSeq++;
await grant();
assert.equal(pending.length,2,'keep the lock while the balance is loading');
S.sel.add(2);
pending[1].resolve({});await first;
assert.equal(drawings,1);
assert.deepEqual([...S.sel],[2],'retain new selections but retire the completed grant');
S.sel=new Set([1]);
const next=grant();await settle();
pending[2].reject(Error('rejected'));await next;
const retry=grant();await settle();
assert.equal(pending.length,4,'a rejected write may be corrected and retried');
pending[3].resolve({done:1});await settle();pending[4].resolve({});await retry;
assert.equal(drawings,2);assert.equal(errors.length,1);
process.stdout.write('done');
'''))

    def test_old_session_cannot_unlock_a_new_grant(self):
        self.run_js(self.callback_script('users', '''
const first=INVOKE;await settle();
S.sessionSeq++;
const second=INVOKE;await settle();
assert.equal(pending.length,2);
pending[0].resolve({done:1});await first;
assert.equal(loads,0);
await INVOKE;
assert.equal(pending.length,2);
pending[1].resolve({done:1});await settle();pending[2].resolve({});await second;
assert.equal(drawings,1);assert.equal(loads,1);process.stdout.write('done');
'''))

    def test_account_details_cannot_offer_actions_on_a_pre_grant_balance(self):
        # Stop when the real drawer would start rendering its user and links.
        opening = section('async function openUser(', '  const used = u.used_up')
        self.run_js('''
const assert=require('node:assert/strict');
const S={view:'users',sessionSeq:1,viewSeq:1,drawerSeq:0,data:{users:[{id:1,extra_gb:0}]}};
const drawer={},view={},$=id=>id==='drawer'?drawer:view;
const pending=[],shown=[],messages=[],t=k=>k,toast=k=>messages.push(k),err=e=>{throw e;};
const api=path=>new Promise(resolve=>pending.push({path,resolve})),load=()=>api('state');
const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
''' + OWNER + opening + '''
  shown.push([u.extra_gb,links.sub]);
}
(async()=>{
 const older=openUser(1), grant=saveUserChange(()=>api('grant'),()=>{});
 await openUser(1);
 assert.deepEqual(pending.map(x=>x.path),['user-links?id=1','grant']);
 pending[1].resolve({ok:true});await settle();
 await openUser(1);
 assert.equal(pending.length,3,'no stale details during the balance read');
 S.data.users=[{id:1,extra_gb:5}];
 pending[2].resolve({});await grant;
 pending[0].resolve({sub:'old'});await settle();
 assert.deepEqual(shown,[]);
 assert.equal(pending[3].path,'user-links?id=1');
 pending[3].resolve({sub:'new'});await older;
 assert.deepEqual(shown,[[5,'new']]);
 const late=openUser(1);S.data.users=[];
 pending[4].resolve({sub:'removed'});await late;
 assert.equal(shown.length,1,'a removed account must not open');
 process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
''')

    def test_reply_success_only_clears_its_own_unchanged_draft(self):
        self.run_js(self.callback_script('feedback', '''
const row={id:1}, other={id:2};
drafts.set(1,'first');drafts.set(2,'other');
const a=fbAct(row,'answer',{answer:'first'});
await fbAct(row,'answer',{answer:'first'});
assert.equal(pending.length,1);
const b=fbAct(other,'answer',{answer:'other'});
drafts.set(1,'newer');
pending[0].resolve({});await settle();pending.at(-1).resolve({});await a;
assert.equal(drawings,0,'another reply is still in flight');
pending[1].resolve({});await settle();pending.at(-1).resolve({});await b;
assert.equal(drawings,1);assert.equal(drafts.get(1),'newer');assert.ok(!drafts.has(2));
process.stdout.write('done');
'''))

    def test_manual_refresh_keeps_feedback_drafts_only_for_the_current_visit(self):
        kit = (Path(__file__).resolve().parents[1] / 'vps2vpn/static/kit.js').read_text(encoding='utf-8')
        limit = kit[kit.index('function feedbackLimit('):kit.index('/* ---------- animation loop')]
        self.run_js('''
const assert = require('node:assert/strict'), nodes = [], messages = [];
const h = (tag, attrs, ...kids) => {
  const el = {tag,...attrs,kids,focus(){},setAttribute(k,v){this[k]=v;},
    replaceChildren(...items){this.kids=items;this.firstChild=items[0];}};
  nodes.push(el); return el;
};
const view = h('div'), $ = id => id === 'view' ? view : ['viewTitle','viewKicker'].includes(id) ? {} : null;
const S = {view:'feedback',viewSeq:1,sessionSeq:1,pageSeq:1,data:{settings:{}},refreshSeq:0,charts:{},sel:new Set([1])};
const scrolls = [], window = {scrollTo:(...args) => scrolls.push(args)};
const document = {body:{style:{}},querySelectorAll:()=>[]}, location = {hash:'#feedback'};
const noop = () => {}, drawHome = noop, drawUsers = noop, drawMembers = noop, drawServers = noop,
  drawMonitor = noop, drawSettings = noop, drawSystem = noop, schedulePoll = noop, setTimeout = noop;
const t = k => k, icon = noop, fmt = {time:String}, KT = {}, PLATFORM_NAMES = {}, chip = noop,
  tip = noop, check = noop, panel = noop, field = () => ({}), loginFrame = noop, L = 'en';
const load = async () => {}, loadDays = load, err = e => {throw e;}, toast = text => messages.push(text);
let finish, lists = 0;
const api = async path => {
  if (path === 'feedback') {lists++; return {items:[{id:1,status:'open',name:'test'}]};}
  if (path === 'feedback/1/answer') return new Promise(resolve => finish = resolve);
  return {text:'test'};
};
''' + section('function renderLogin(', 'function drawerCurrent(') +
                    section('function go(v, how)', '/* ---------------- overview') +
                    section('async function drawFeedback(', '/* ---------------- servers:') + limit + '''
(async () => {
  const last = fn => nodes.filter(fn).at(-1);
  const open = async () => {
    await Promise.resolve();
    await last(n => n['aria-expanded'] === 'false').onclick();
    return last(n => n.tag === 'textarea');
  };
  const edit = (area, text) => {area.value = text; area.oninput();};
  await drawFeedback();
  const original = await open(); edit(original, 'unsent');
  await refresh(true);
  const restored = await open();
  assert.equal(restored.value, 'unsent');
  assert.equal(lists, 2, 'the list still refreshes');
  const sending = last(n => n.tag === 'button' && n.kids.includes('fb_answer')).onclick();
  await refresh(true);
  assert.equal(lists, 2, 'keep the current editor until the reply finishes');
  edit(restored, 'newer');
  finish({}); await sending;
  assert.equal((await open()).value, 'newer');
  assert.deepEqual(messages, ['fb_kept']);
  assert.deepEqual(scrolls, [], 'manual refresh keeps the scroll position');
  go('home', 'none'); go('feedback', 'none');
  assert.deepEqual(scrolls, [[0,0],[0,0]], 'fresh visits start at the top');
  const next = await open(); assert.equal(next.value, '');
  edit(next, 'private'); renderLogin(); assert.equal(S.sel.size, 0); go('feedback', 'none');
  assert.equal((await open()).value, '', 'a new session cannot recover another login’s text');
  process.stdout.write('done');
})().catch(e => {console.error(e); process.exit(1);});
''')

    def test_failed_reply_is_editable_and_can_be_retried(self):
        self.run_js(self.callback_script('feedback', '''
const row={id:1};drafts.set(1,'draft');
const a=fbAct(row,'answer',{answer:'draft'});
pending[0].reject(Error('offline'));await a;
assert.equal(drawings,0);assert.equal(errors.length,1);assert.equal(drafts.get(1),'draft');
const b=fbAct(row,'answer',{answer:'draft'});
assert.equal(pending.length,2);pending[1].resolve({});await settle();
pending.at(-1).resolve({});await b;
assert.equal(drawings,1);assert.equal(drafts.size,0);process.stdout.write('done');
'''))

    def test_current_mutations_still_refresh(self):
        for page in CALLBACKS:
            with self.subTest(page=page):
                self.run_js(self.callback_script(page, '''
const action=INVOKE;await settle();pending[0].resolve({ok:true});await settle();
if(loads)pending.at(-1).resolve({});await action;await settle();
assert.equal(drawings,1);assert.deepEqual(errors,[]);process.stdout.write('done');
'''))

    def test_old_callbacks_cannot_submit_in_a_new_session(self):
        for page in CALLBACKS:
            if page == 'users':
                continue  # bulk captures the current selection when invoked, not a page closure.
            with self.subTest(page=page):
                self.run_js(self.callback_script(page, '''
S.sessionSeq++;await INVOKE;assert.equal(pending.length,0);process.stdout.write('done');
'''))

    def test_same_page_gets_only_render_the_latest_request(self):
        for page, draw in DRAW.items():
            for stale_fails in (False, True):
                with self.subTest(page=page, stale_fails=stale_fails):
                    prelude = '''
const assert=require('node:assert/strict'),S={view:PAGE,viewSeq:1,pageSeq:0,sessionSeq:1,data:{settings:{}}};
let paintings=0;const view={replaceChildren(){paintings++;}};
const $=()=>view,h=()=>({}),retryBox=()=>({}),errors=[],err=e=>errors.push(e);
const pending=[],api=path=>new Promise((resolve,reject)=>pending.push({path,resolve,reject}));
'''.replace('PAGE', repr(page))
                    script = '''
(async()=>{
const old=NAME(),split=pending.length,fresh=NAME();
pending.slice(split).forEach(p=>p.reject(Error('fresh error')));await fresh;
assert.equal(paintings,3);assert.equal(errors.length,1);
pending.slice(0,split).forEach(p=>FAIL?p.reject(Error('old error')):p.resolve({}));await old;
assert.equal(paintings,3,'the old response must not replace the current retry form');
assert.equal(errors.length,1,'old failures must stay out of the new view');
assert.equal(pending.length,split*2,'a stale servers reply must not issue node-status');
process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
'''.replace('NAME', 'draw' + page.title()).replace('FAIL', str(stale_fails).lower())
                    self.run_js(prelude + OWNER + draw + script)

    def test_port_confirmation_from_an_older_visit_cannot_submit(self):
        self.run_js('''
const assert=require('node:assert/strict'),S={view:'settings',viewSeq:1,pageSeq:0,sessionSeq:1};
const view={},$=()=>view;let confirm,calls=0;
const confirmBox=()=>new Promise(r=>confirm=r),api=async()=>{calls++;};
const t=k=>k==='change_port_q'?()=>k:k;
''' + OWNER + section('async function changePort(', '/* ---------------- users') + '''
(async()=>{const operation=changePort('reality','REDACTED',()=>{});
S.viewSeq+=2;confirm(true);await operation;assert.equal(calls,0);process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
''')

    def test_opening_the_next_form_clears_old_success_receipts_only(self):
        self.run_js("""
const assert=require('node:assert/strict');
let editing=false, receipts=3;
const S={}, drawerPush=()=>{}, t=k=>k;
const drawer={classList:{contains:()=>false,add(){}}, setAttribute(){},
  querySelector:q=>q==='form' && editing ? {} : null};
const $=()=>drawer;
const document={body:{style:{}},querySelectorAll:q=>{
  if(q==='.app,.tabbar')return [];
  assert.equal(q,'#toasts .toast:not(.err)');
  return Array.from({length:receipts},()=>({remove(){receipts--;}}));
}};
""" + section('function openDrawer()', 'function closeDrawer(') + """
openDrawer();
assert.equal(receipts,3);
editing=true;
openDrawer();
assert.equal(receipts,0);
process.stdout.write('done');
""")

    def test_user_drawers_preserve_concurrent_changes_and_require_explicit_limits(self):
        self.run_js(r"""
const assert = require('node:assert/strict');
const S = {view:'users', drawerSeq:0, data:{settings:{traffic_rate:1}, servers:[]}};
const drawer={replaceChildren(){}}, $=id=>id==='drawer'?drawer:null;
const L='en', KT={cancel:'Cancel'}, t=k=>k, icon=k=>k, check=()=>null;
const openDrawer=()=>{}, closeDrawer=()=>{}, drawUsers=()=>{}, setTimeout=()=>{};
const toast=()=>{}, err=e=>{throw e;}, load=async()=>{};
const sent=[], api=async (path,body)=>{sent.push({path,body});return {ok:true,ids:[1]};};
let form, fields, checks;
const field=(label,input)=>{fields[label]=input;return {firstChild:{}};};
function h(tag,attrs) {
  const el={...attrs,value:String(attrs?.value??'')};
  if (tag==='form') {
    form=el;
    el.reportValidity=()=>Object.values(fields).every(f=>f.disabled || !f.required || f.value!=='');
  }
  if (el.type==='checkbox') checks.push(el);
  return el;
}
""" + section('function drawerCurrent(', 'function logoField(') +
                    section('function serverChoices()', 'function requestActions(') +
                    section('function batchAdd()', '// The drawer is one step') + r"""
const u={id:7,name:'A',quota_gb:50,expire_at:0,expire_after_days:10,note:'',servers:['main'],
         reset_day:1,max_ips:2,speed_mbps:0,throttle_mbps:0};
function draw(user) {
  fields={}; checks=[];
  if (user==='batch') batchAdd(); else editUser(user);
}
const submit=()=>form.onsubmit({preventDefault(){}});
const mode=v=>{fields.exp_mode.value=v;fields.exp_mode.onchange();};
(async()=>{
  draw(u);
  fields.note.value='Updated';
  await submit();
  assert.deepEqual(sent.pop(),{path:'users/7/save',body:{note:'Updated'}},
    'a note change must not undo a concurrent top-up, first use or main-only restriction');
  S.data.servers=[{id:'b',name:'B',rate:1}];
  draw(u);
  checks[2].checked=true;
  await submit();
  assert.deepEqual(sent.pop().body,{servers:['main','b']});
  draw(u);
  checks[0].checked=true; checks[0].onchange();
  await submit();
  assert.deepEqual(sent.pop().body,{servers:''});
  draw({...u,expire_at:100,expire_day:'2030-02-01',expire_after_days:0});
  fields.expire.value='';
  await submit();
  assert.equal(sent.length,0);
  mode('first'); fields.exp_first_days.value='5';
  await submit();
  assert.deepEqual(sent.pop().body,{expire_at:0,expire_after_days:5});
  for (const user of [u,null,'batch']) {
    draw(user);
    if (!user) fields.name.value='New';
    fields.quota.value='';
    await submit();
    assert.equal(sent.length,0);
    fields.quota.value='0';
    for (const m of user==='batch'?['first','days']:['first']) {
      mode(m); fields.exp_first_days.value='';
      await submit();
      assert.equal(sent.length,0);
    }
    mode('never');
    await submit();
    const {body}=sent.pop();
    assert.equal(body.quota_gb,0);
    assert.equal(body.expire_after_days,0);
    assert.equal(user==='batch'?body.expire_days:body.expire_at,0);
  }
  process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
""")

    def test_drawer_reload_failure_cannot_repeat_a_saved_action_or_close_a_new_drawer(self):
        for name in ('batchAdd', 'editUser', 'openUser'):
            start = SOURCE.index(('async ' if name == 'openUser' else '') + 'function ' + name + '(')
            if name == 'openUser':
                owner = SOURCE[SOURCE.index('  const seq =', start):SOURCE.index('  let links;', start)]
                callback = section('  const act = async (btn, fn, ok)', '  const actBtn =')
                invoke = "act({},()=>api('synthetic',{}))"
            else:
                end = SOURCE.index('  const f =' if name == 'batchAdd' else '  const isNew =', start)
                owner = SOURCE[SOURCE.index('\n', start) + 1:end]
                begin = SOURCE.index('  form.onsubmit = async e => {', start)
                callback = SOURCE[begin:SOURCE.index("  $('drawer').replaceChildren", begin)]
                invoke = 'form.onsubmit({preventDefault(){}})'
            for phase in ('request', 'reload', 'failed write', 'failed reload', 'stale failed reload'):
                with self.subTest(drawer=name, phase=phase):
                    prelude = '''
const assert=require('node:assert/strict');
const S={view:'users',viewSeq:1,pageSeq:0,sessionSeq:1,drawerSeq:0,sel:new Set()};
const view={},drawer={},$=id=>id==='drawer'?drawer:view;
let closed=0,drawings=0;const form={reportValidity:()=>true},save={},isNew=false,u={id:1,expire_day:''};
const f=Object.fromEntries(['prefix','count','quota','reset','mode','days','ips','note','name','exp','first','speed','slow'].map(k=>[k,{value:k==='mode'?'never':'0'}]));
const pick={changed:()=>false},messages=[],t=k=>k,toast=(k,kind)=>messages.push([k,kind]),err=e=>messages.push([e.message,'err']);
const pending=[],api=()=>new Promise((resolve,reject)=>pending.push(Object.assign(resolve,{reject}))),load=()=>api();
const closeDrawer=()=>{closed++;S.drawerSeq++;},drawUsers=()=>{drawings++;},go=drawUsers;
const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
'''
                    if phase in ('request', 'reload'):
                        scenario = '''
const action=INVOKE;await settle();
BEFORE
S.drawerSeq++; S.sel.add(7);
pending.at(-1)({ids:[2],id:2});await settle();
assert.equal(pending.length,2,'a closed drawer still needs a balance refresh');
pending[1]({});await action;
assert.equal(messages.length,1,'acknowledge the write');
assert.equal(closed,0);assert.equal(drawings,1);
assert.deepEqual([...S.sel],[7],'do not select a previous batch');
process.stdout.write('done');
'''.replace('INVOKE', invoke).replace('BEFORE', '' if phase == 'request' else 'pending[0]({ids:[2],id:2});await settle();assert.equal(pending.length,2);')
                    else:
                        scenario = '''
const run=()=>INVOKE, action=run();await settle();
assert.equal(pending.length,1);
if (PHASE==='failed write') {
  pending[0].reject(Error('rejected'));await action;
  assert.equal(closed,0);assert.equal(save.disabled,false);assert.deepEqual(messages,[['rejected','err']]);
} else {
  pending[0]({ids:[2],id:2});await settle();assert.equal(pending.length,2);
  const stale=PHASE==='stale failed reload';
  if (stale) S.drawerSeq++;
  pending[1].reject(Error('offline'));await action;
  assert.equal(closed,stale?0:1);assert.equal(drawings,0);
  assert.equal(messages[0][1],undefined,'first acknowledge the successful write');
  assert.deepEqual(messages.at(-1),['users_refresh_failed','err']);
  if(!stale) {
    assert.equal(save.disabled,true);
    await run();assert.equal(pending.length,2,'a retry must not repeat a committed operation');
  }
}
process.stdout.write('done');
'''.replace('INVOKE', invoke.replace('act({},', 'act(save,')).replace('PHASE', repr(phase))
                        if name == 'editUser':
                            prelude = prelude.replace('isNew=false', 'isNew=true').replace('changed:()=>false', "value:()=>''")
                    self.run_js(prelude + OWNER + '\n(async()=>{\n' + owner + callback + scenario + '\n})().catch(e=>{console.error(e);process.exit(1);});')

    def test_direct_and_bulk_additions_report_skips_in_both_languages(self):
        # The real translations exceed the Windows command-line limit. Send the script on stdin.
        source = section('const T =', 'const PROTO =') + OWNER + CALLBACKS['users'][0]
        action = section('  const act = async (btn, fn, ok)', '  const actBtn =')
        script = '''
const assert=require('node:assert/strict'), navigator={language:'en'};
const S={view:'users',sel:new Set([1,2]),viewSeq:1,pageSeq:1,sessionSeq:1,q:'',data:{users:[{id:1},{id:2}]}};
const view={},$=()=>view,current=()=>true,messages=[];
let reply,refreshes=0;
const api=async()=>reply,modal=async()=>5,load=async()=>{refreshes++;},drawUsers=()=>{},closeDrawer=()=>{};
const toast=(text,kind)=>messages.push([text,kind]),err=e=>{throw e;};
''' + source + action + '''
(async()=>{
  for (L of ['zh','en']) {
    const previous=refreshes;
    for (const why of ['unlimited','no_expiry','unavailable','unchanged']) {
      reply={done:1,applied:0,skipped:1,skip_reason:why};
      const key='skip_'+why;
      assert.ok(T[L][key]);
      await act({},api,t(why==='no_expiry'?'extended':'added'));
      assert.deepEqual(messages.pop(),[T[L][key],'err']);
    }
    reply={done:2,applied:1,skipped:1};
    await bulk('add_gb');
    assert.deepEqual(messages.pop(),[L==='zh'?'已更新 1 个用户，跳过 1 个':'Updated 1 user, skipped 1',undefined]);
    reply={done:2,applied:0,skipped:2};
    await bulk('extend');
    assert.deepEqual(messages.pop(),[t('bulk_result')(0,2),'err']);
    reply={done:1,applied:1,skipped:0};
    await act({},api,t('added'));
    assert.deepEqual(messages.pop(),[t('added'),undefined]);
    reply={done:2}; // A cached page can also meet an older server.
    await bulk('add_extra');
    assert.deepEqual(messages.pop(),[t('bulk_done')+' 2',undefined]);
    assert.equal(refreshes,previous+8);
    assert.equal(messages.length,0);
  }
  process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
'''
        result = subprocess.run(['node', '-'], input=script, encoding='utf-8', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'done')

    def test_drawer_ownership_survives_an_unrelated_page_redraw(self):
        self.run_js('''
const assert=require('node:assert/strict'),S={view:'settings',viewSeq:1,pageSeq:0,sessionSeq:1,drawerSeq:1};
const view={},drawer={},$=id=>id==='drawer'?drawer:view;
''' + OWNER + '''
const owned=drawerCurrent(1);pageCurrent('settings',true);
assert.equal(owned(),true,'a background page render cannot disable an active drawer');
S.drawerSeq++;assert.equal(owned(),false);process.stdout.write('done');
''')

    def test_ai_panel_initial_get_cannot_replace_a_later_manual_result(self):
        self.run_js('''
const assert=require('node:assert/strict'),S={view:'system',viewSeq:1,pageSeq:0,sessionSeq:1};
const view={},$=()=>view,t=k=>k,icon=()=>({});
const h=(tag,attrs,...children)=>({tag,style:{},isConnected:true,children,replaceChildren(...next){this.children=next;}});
const panel=(title,sub,btn,box)=>({btn,box}),retryBox=()=>({retry:true});
const pending=[],api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
''' + OWNER + section('function aiPanel()', 'function securityPanel()') + '''
(async()=>{const p=aiPanel(),manual=p.btn.onclick();assert.equal(pending.length,2);
pending[1].resolve({result:null});await manual;const current=p.box.children[0];
pending[0].resolve({result:{}});for(let i=0;i<8;i++)await Promise.resolve();
assert.equal(p.box.children[0],current);assert.equal(current.children[0],'ai_never');process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
''')

    def test_security_retry_only_commits_the_latest_response(self):
        self.run_js('''
const assert=require('node:assert/strict'),S={view:'system',viewSeq:1,pageSeq:0,sessionSeq:1};
const view={},$=()=>view,t=k=>k,icon=()=>({});
const nodes=[],h=(tag,attrs,...children)=>{const n={tag,style:{},isConnected:true,children,replaceChildren(...next){this.children=next;}};nodes.push(n);return n;};
const panel=(...children)=>h('panel',null,...children),retryBox=(message,retry)=>({message,retry});
const pending=[],api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
''' + OWNER + section('function securityPanel()', '\nfunction drawSystem()') + '''
(async()=>{securityPanel();pending[0].reject(Error('initial'));await settle();
const history=nodes.find(n=>n.children[0]?.retry),retry=history.children[0].retry;
const old=retry(),fresh=retry();pending[2].reject(Error('current'));await fresh;
const current=history.children[0];pending[1].resolve({});await old;
assert.equal(history.children[0],current);assert.equal(current.message,'current');process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
''')

    def security_script(self, scenario, enabled=True):
        return '''
const assert=require('node:assert/strict'),S={view:'system',viewSeq:1,pageSeq:0,sessionSeq:1};
const view={},$=()=>view,t=k=>k,icon=()=>({}),chip=()=>({}),field=()=>({});
const nodes=[],h=(tag,attrs,...children)=>{const n={...attrs,tag,style:{},value:'',isConnected:true,children,focus(){},select(){},replaceChildren(...next){this.children=next;}};nodes.push(n);return n;};
const panel=(...children)=>h('panel',null,...children),retryBox=()=>({});
const pending=[],api=(path,body)=>new Promise((resolve,reject)=>pending.push({path,body,resolve,reject}));
const load=()=>api('reload'),messages=[],toast=x=>messages.push(x),err=e=>messages.push(e.message);
let confirm;const modal=()=>new Promise(resolve=>confirm=resolve);
const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
const button=label=>nodes.find(n=>n.tag==='button'&&n.children.includes(label));
''' + OWNER + section('function securityPanel()', '\nfunction drawSystem()') + '''
(async()=>{securityPanel();pending[0].resolve({totp:ENABLED,sessions:2,logins:[],devices:[]});await settle();
SCENARIO
process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
'''.replace('ENABLED', str(enabled).lower()).replace('SCENARIO', scenario)

    def test_totp_modal_cannot_submit_after_another_visit_session_or_render(self):
        for transition in ('S.viewSeq+=2;', 'S.sessionSeq++;', "pageCurrent('system',true);"):
            with self.subTest(transition=transition):
                self.run_js(self.security_script('''
const action=button('totp_disable').onclick();await settle();
TRANSITION
confirm('REDACTED');await action;
assert.equal(pending.length,1,'an obsolete password modal cannot submit');
assert.deepEqual(messages,[]);
'''.replace('TRANSITION', transition)))

    def test_security_mutation_receipts_cannot_refresh_or_notify_another_visit(self):
        for action_name in ('totp_disable', 'totp_confirm', 'logout_others'):
            for phase in (('post',) if action_name == 'logout_others' else ('post', 'reload')):
                with self.subTest(action=action_name, phase=phase):
                    setup = ''
                    if action_name == 'totp_confirm':
                        setup = "const enabling=button('totp_enable').onclick();pending.at(-1).resolve({secret:'REDACTED',uri:'https://example.com'});await enabling;"
                    start = "const action=button('" + action_name + "').onclick();await settle();"
                    if action_name == 'totp_disable':
                        start += "confirm('REDACTED');await settle();"
                    before = '' if phase == 'post' else "pending.at(-1).resolve({});await settle();assert.equal(pending.at(-1).path,'reload');"
                    self.run_js(self.security_script(setup + start + before + '''
const count=pending.length,prior=messages.length;S.viewSeq+=2;
pending.at(-1).resolve({});await action;await settle();
assert.equal(pending.length,count,'no stale reload or security fetch');
assert.equal(messages.length,prior,'no stale success notification');
''', enabled=action_name != 'totp_confirm'))

    def test_current_totp_confirmation_still_reloads_and_reports_success(self):
        self.run_js(self.security_script('''
const enabling=button('totp_enable').onclick();pending.at(-1).resolve({secret:'REDACTED',uri:'https://example.com'});await enabling;
const action=button('totp_confirm').onclick();pending.at(-1).resolve({});await settle();
assert.equal(pending.at(-1).path,'reload');pending.at(-1).resolve({});await action;
assert.equal(pending.at(-1).path,'security');assert.deepEqual(messages,['totp_on']);
pending.at(-1).resolve({totp:true,sessions:1,logins:[],devices:[]});await settle();
''', enabled=False))

    def test_old_security_enable_failure_is_not_reported_in_the_new_view(self):
        self.run_js(self.security_script('''
const enabling=button('totp_enable').onclick();S.sessionSeq++;
pending.at(-1).reject(Error('old failure'));await enabling;assert.deepEqual(messages,[]);
''', enabled=False))

    def test_settings_and_system_success_toasts_belong_to_the_current_page(self):
        callbacks = {
            'cert': ('settings', section('  certBtn.onclick =', '  const saveBtn ='), 'certBtn'),
            'password': ('system', section('  pwBtn.onclick =', '  const restore ='), 'pwBtn'),
            'rules': ('system', section('  rulesBtn.onclick =', '  const restartBtn ='), 'rulesBtn'),
            'restart': ('system', section('  restartBtn.onclick =', "  $('view').replaceChildren(h('section', {class: 'page'},\n    h('div', {class: 'grid g-2-1'},\n      panel(t('doctor')"), 'restartBtn'),
        }
        for name, (page, callback, button_name) in callbacks.items():
            with self.subTest(action=name):
                self.run_js('''
const assert=require('node:assert/strict'),S={view:PAGE,viewSeq:1,pageSeq:0,sessionSeq:1};
const view={},$=()=>view,t=k=>k,messages=[],toast=x=>messages.push(x),err=e=>messages.push(e.message);
const certBtn={},pwBtn={},rulesBtn={},restartBtn={},pw={user:{value:'REDACTED'},old:{value:'REDACTED'},nw:{value:'REDACTED'}};
let finish;const api=()=>new Promise(resolve=>finish=resolve),confirmBox=async()=>true;
'''.replace('PAGE', repr(page)) + OWNER + "const current=pageCurrent(S.view);\n" + callback + '''
(async()=>{const action=BUTTON.onclick();for(let i=0;i<8;i++)await Promise.resolve();
S.viewSeq+=2;finish({});await action;assert.deepEqual(messages,[]);process.stdout.write('done');
})().catch(e=>{console.error(e);process.exit(1);});
'''.replace('BUTTON', button_name))


if __name__ == '__main__':
    unittest.main()
