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
    'members': (section('  const fbAct =', '  const fbDetail ='), "fbAct({id:1},'done')"),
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
    start = SOURCE.index('function ' + name + '() {')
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
pending.at(-1).resolve({done:1}); await action; await settle();
assert.equal(drawings,0,'a later form must retain its current contents');
assert.deepEqual(errors,[]);
process.stdout.write('done');
'''
                        before = '' if stage == 'mutation' else 'pending[0].resolve({ok:true});await settle();assert.equal(loads,1);'
                        self.run_js(self.callback_script(page, script.replace('BEFORE', before).replace('TRANSITION', transition)))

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

    def test_old_drawer_save_cannot_close_a_new_drawer(self):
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
            for phase in ('request', 'reload'):
                with self.subTest(drawer=name, phase=phase):
                    prelude = '''
const assert=require('node:assert/strict');
const S={view:'users',viewSeq:1,pageSeq:0,sessionSeq:1,drawerSeq:0,sel:new Set()};
const view={},drawer={},$=id=>id==='drawer'?drawer:view;
let closed=0,drawings=0;const form={},save={},isNew=false,u={id:1,expire_day:''};
const f=Object.fromEntries(['prefix','count','quota','reset','mode','days','ips','note','name','exp','first','speed','slow'].map(k=>[k,{value:k==='mode'?'never':'0'}]));
const pick={value:()=>''},t=k=>k,toast=()=>{},err=e=>{throw e;};
const pending=[],api=()=>new Promise(resolve=>pending.push(resolve)),load=()=>api();
const closeDrawer=()=>{closed++;S.drawerSeq++;},drawUsers=()=>{drawings++;},go=drawUsers;
const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
'''
                    scenario = '''
const action=INVOKE;await settle();
BEFORE
S.drawerSeq++;
pending.at(-1)({ids:[2],id:2});await action;
assert.equal(closed,0);assert.equal(drawings,0);process.stdout.write('done');
'''.replace('INVOKE', invoke).replace('BEFORE', '' if phase == 'request' else 'pending[0]({ids:[2],id:2});await settle();assert.equal(pending.length,2);')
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
