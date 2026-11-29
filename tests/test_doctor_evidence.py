"""Unknown and optional warnings cannot make CLI, Telegram or the panel say all good."""
import json
import os
import shutil
import subprocess
from unittest import mock

from tests import test_unit as tu
from vps2vpn import db, doctor, jobs


class DoctorEvidence(tu.Base):
    def test_summary_matrix(self):
        passed = doctor._check('a', True)
        failed = doctor._check('b', False)
        unknown = doctor._check('c', None, key='check_failed')
        warning = doctor._check('d', None, key='self_chosen')
        skipped = doctor._check('e', None, key='skip_xray')
        for rows, expected in (([passed], 'pass'), ([passed, skipped], 'pass'), ([failed, unknown], 'fail'),
                               ([unknown], 'unknown'), ([warning], 'warning'), ([skipped], 'skipped'), ([], 'unknown')):
            with self.subTest(state=expected, rows=rows):
                self.assertEqual(doctor.summarize(rows)['state'], expected)
                self.assertEqual('All good' in doctor.report_text(rows), expected == 'pass')

    def test_unknown_preserves_localized_guidance(self):
        row = doctor._check('certificate', None, 'self-signed', 'choose automatic', 'self_chosen')
        for lang in ('en', 'zh'):
            result = doctor.localized([row], lang)[0]
            self.assertEqual(result['state'], 'warning')
            self.assertTrue(result['fix'])
        self.assertEqual(doctor.state_of({'ok': None, 'state': 'pass'}), 'unknown')

    def test_telegram_keeps_unknown_in_both_languages(self):
        rows = [doctor._check('address', None, 'unavailable', key='ip_unknown')]
        with mock.patch.object(doctor, 'run_all', return_value=rows):
            for lang in ('zh', 'en'):
                db.set_settings(language=lang)
                result = jobs.tg_command('/doctor')
                self.assertNotIn('✅', result)
                self.assertIn('⚠️', result)

    def test_disabled_dependencies_do_not_mask_other_failure(self):
        rows = [doctor._check('service_xray', False), doctor._check('reality_camouflage', None, key='skip_xray')]
        summary = doctor.summarize(rows)
        self.assertEqual((summary['state'], summary['fail'], summary['skipped']), ('fail', 1, 1))

    def test_check_exception_is_isolated_and_stays_unknown(self):
        functions = ('services', 'reality_handshake', 'hysteria_api', 'udp_listening', 'port_hopping', 'certificate',
                     'kernel', 'clock', 'outbound', 'resources', 'versions', 'rule_mirror', 'speed_limits', 'public_address')
        patches = [mock.patch.object(doctor, name, return_value=[]) for name in functions]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        def services(settings):
            raise OSError('synthetic failure')
        with mock.patch.object(doctor, 'services', services):
            result = doctor.run_all()
        self.assertEqual(doctor.summarize(result)['state'], 'unknown')

    def test_real_panel_function_does_not_render_unknown_as_green(self):
        if not shutil.which('node'):
            self.skipTest('needs Node for panel function')
        path = os.path.join(os.path.dirname(doctor.__file__), 'static', 'app.js')
        with open(path, encoding='utf-8') as src:
            source = src.read()
        source = source[source.index('async function runDoctor('):source.index('const AI_KIND')]
        script = """
const fixtures = JSON.parse(require('fs').readFileSync(0, 'utf8'));
let current, rendered;
const L='en', t=k=>k, tn=k=>k, h=(tag,props,...children)=>({tag,props,children});
const chip=(tone,text)=>({tone,text}), xdetail=()=>null, retryBox=()=>null;
const api=async()=>current;
""" + source + """
(async()=>{const out=[];for(current of fixtures){
const box={replaceChildren:(...children)=>{rendered=children}};
await runDoctor({},box);out.push(rendered[0].children[0]);}
process.stdout.write(JSON.stringify(out));})();
"""
        fixtures = [{'results': [{'ok': None, 'id': 'a'}]}, {'results': []},
                    {'results': [{'ok': True, 'id': 'a'}]},
                    {'results': [{'ok': None, 'id': 'a', 'state': 'skipped'}]},
                    {'results': [{'ok': None, 'id': 'a'}], 'summary': {'state': 'warning'}, 'summary_text': 'Reminder'}]
        result = subprocess.run(['node', '-e', script], input=json.dumps(fixtures), text=True,
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([row['tone'] for row in json.loads(result.stdout)], ['warn', 'warn', 'ok', 'warn', 'warn'])
