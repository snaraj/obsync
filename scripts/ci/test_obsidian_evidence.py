"""Run the native driver's privacy and credential-evidence refusal controls."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from miniyaml import loads


class ObsidianEvidence(unittest.TestCase):
    def test_macos_job_requires_native_encrypted_restart(self):
        workflow = Path(__file__).resolve().parents[2] / '.github/workflows/desktop-native.yml'
        document, = loads(workflow.read_text())
        job = document['jobs']['obsidian-macos']
        self.assertEqual(job['runs-on'], 'macos-15')
        self.assertEqual(job['env'].get('OBSYNC_E2E_SECRET_STORE'), 'macos')
        self.assertEqual(job['strategy']['matrix']['launch-order'], ['simultaneous', 'serialized'])
        self.assertFalse(job['strategy']['fail-fast'])
        self.assertEqual(job['env'].get('OBSYNC_E2E_LAUNCH_ORDER'), '${{ matrix.launch-order }}')
        self.assertTrue(job['env']['OBSYNC_E2E_RUN_ID'].endswith('-macos-${{ matrix.launch-order }}'))
        steps = [step for step in job['steps'] if 'scripts/ci/obsidian-host.sh' in step.get('run', '')]
        self.assertEqual(len(steps), 1)
        self.assertNotIn('if', job)
        self.assertNotIn('if', steps[0])
        self.assertNotIn('OBSYNC_E2E_SECRET_STORE', steps[0].get('env', {}))
        self.assertEqual(steps[0]['run'], 'scripts/ci/obsidian-host.sh "${GITHUB_WORKSPACE}/target/release/obsyncd"')
        self.assertFalse(job.get('continue-on-error', False))
        self.assertFalse(steps[0].get('continue-on-error', False))
        for native in ('obsidian-linux', 'obsidian-macos', 'obsidian-windows'):
            self.assertNotIn('OBSYNC_E2E_CUSTODY_PROBE', document['jobs'][native].get('env', {}))
            for step in document['jobs'][native]['steps']:
                self.assertNotIn('OBSYNC_E2E_CUSTODY_PROBE', step.get('env', {}))

    def test_a_failed_windows_unpack_stops_the_run(self):
        # Cut from the committed script, so this judges the refusal the Windows
        # job runs. Only cygpath and the system's tar are stand-ins.
        script = Path(__file__).with_name('obsidian-host.sh').read_text()
        committed = [re.search(part, script, re.M | re.S).group() for part in (
            r'^native\(\) \{.*?^\}\n', r'^deny\(\) \{.*?^\}\n',
            r'^  "\$\(cygpath -S\)/tar\.exe" .*?^  caddy=[^\n]*\n')]
        harness = '\n'.join([
            'set -euo pipefail',
            'os=windows system="$1" scratch="$2" trusted=yes distro= server_pid=',
            'cygpath() { if [ "$1" = -S ]; then printf %s "${system}"; else printf %s "$2"; fi; }',
            *committed, 'printf "continued with a %s file" "$(cat "${caddy}")"'])
        refusal = 'obsidian-host: DENY the Windows tar could not unpack caddy.exe from its archive'
        for name, tar, code, continued in (
            ('unpacked', 'printf whole > "$4/$5"', 0, 'continued with a whole file'),
            ('failed part way', 'printf partial > "$4/$5"; exit 1', 1, ''),
            ('no such program', None, 1, ''),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as scratch:
                system = Path(scratch) / 'system'
                system.mkdir()
                if tar:
                    (system / 'tar.exe').write_text(f'#!/bin/sh\n{tar}\n')
                    (system / 'tar.exe').chmod(0o700)
                result = subprocess.run(['bash', '-c', harness, 'unpack', str(system), scratch],
                                        capture_output=True, text=True, check=False)
                self.assertEqual((result.returncode, result.stdout), (code, continued), result.stderr)
                self.assertEqual(refusal in result.stderr.splitlines(), code != 0, result.stderr)

    def test_reduced_custody_and_capture_refusals(self):
        result = subprocess.run(
            ["node", "--test", str(Path(__file__).with_name("obsidian-evidence.test.mjs")),
             str(Path(__file__).with_name("obsidian-redirect.test.mjs"))],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("real loopback custody refusal requires native reachability", result.stdout,
                      "pre-persistence native custody refusal controls must actually execute")
        self.assertIn("real loopback fixture proves ten redirect refusals", result.stdout,
                      "the native redirect refusal controls must actually execute")
