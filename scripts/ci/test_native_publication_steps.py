"""Execute native-release publication against a closed, file-backed REST model.

The real workflow shell and release validator run. Only gh/curl/sleep are
replaced; unexpected calls fail, and the model never opens a network socket.
Lost responses, partial uploads and changed download bytes must be settled
from readback before publication can count as success.
"""

import base64
import functools
import hashlib
import io
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import traceback
import unittest
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import miniyaml
import release_contract as contract
from test_community_release import VERSION, bundle, digest, native_arguments
from test_release_contract import Repository, locks, main_run_record, manifest_arguments
from test_server_archives import SERVER_VERSION, server_tree
from test_cli_package_contract import cli_bundle

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/release-publisher.yml"

STAND_IN = r'''#!/bin/bash
# Stands in for gh, curl, sleep, cosign, trivy and docker. It asks `model`, in
# the test's own process: an audit makes up to 31 of these calls, and a Python
# started for each would take as long as everything else the audit does.
# Unanswered, it fails: bash refuses the empty status on the last line.
printf '%s\0' "$#" "${0##*/}" "$@" >&"${MODEL_FD}"
read -r status stream length <&"${MODEL_FD}"
[ "${length}" -eq 0 ] || head -c "${length}" <&"${MODEL_FD}" >&"${stream}"
exit "${status}"
'''


def model(tool, args, environ):
    """What one stand-in call does to the state, then its status and output."""
    path = Path(environ['MODEL_STATE'])
    state = json.loads(path.read_text())
    scenario = environ.get('MODEL_SCENARIO', '')
    actor = {'login': 'github-actions[bot]', 'id': 41898282}
    def done(code=0, output=''):
        path.write_text(json.dumps(state))
        raise Answered(code, output)
    def argument(flag):
        return args[args.index(flag) + 1]
    def record(operation):
        state['calls'].append(operation)
    if tool == 'sleep':
        done()
    if tool == 'docker':
        assert args[:2] == ['buildx', 'build'] and args[-1] == '.'
        prefix = 'type=local,dest='
        assert argument('--output').startswith(prefix)
        destination = Path(argument('--output')[len(prefix):])
        assert destination.parent == Path(environ['RUNNER_TEMP'])
        if argument('--target') == 'server-dist':
            platform = argument('--platform')
            assert platform in ('linux/amd64', 'linux/arm64')
            shutil.copytree(Path(environ['SERVER_TREES']) / platform.replace('/', '-'), destination)
            record('export-server:' + platform); done()
        assert argument('--target') == 'bundle' and argument('--platform') == 'linux/amd64'
        destination.mkdir()
        for member in Path(environ['PLUGIN_DIRECTORY']).iterdir():
            assert member.is_file() and member.name in ('main.js', 'manifest.json', 'styles.css')
            (destination / member.name).write_bytes(member.read_bytes())
        record('export-bundle'); done()
    if tool in ('cosign', 'trivy'):
        assert args[-1] in state['signed_targets']
        record(tool + ':' + args[-1]); done()
    if tool == 'gh':
        if args[:2] == ['attestation', 'verify']:
            member = Path(args[2])
            record('attestation:' + member.name)
            path.write_text(json.dumps(state))
            expected = state['provenance']
            required = {
                '--repo': 'snaraj/obsync',
                '--cert-identity': 'https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main',
                '--cert-oidc-issuer': 'https://token.actions.githubusercontent.com',
                '--source-ref': 'refs/heads/main',
                '--source-digest': expected['source_sha'],
                '--signer-digest': expected['source_sha'],
                '--predicate-type': 'https://slsa.dev/provenance/v1',
            }
            assert all(argument(flag) == value for flag, value in required.items())
            assert '--deny-self-hosted-runners' in args
            assert hashlib.sha256(member.read_bytes()).hexdigest() == expected['files'][member.name]
            if '--bundle' in args:
                assert Path(argument('--bundle')).read_text() == 'SENTINEL-BUILD-BUNDLE'
            done(1 if scenario == 'attestation:' + member.name else 0)
        if args[:2] == ['api', '--method'] and args[2] == 'GET':
            record('read-api:' + args[-1])
            done(output=json.dumps(state['api'][args[-1]]))
        if args[:2] == ['release', 'create']:
            assert state['release'] is None
            assert '--draft' in args and '--verify-tag' in args
            record('create')
            state['release'] = dict(id=42, author=actor, tag_name=args[2], name=argument('--title'),
                                    body=Path(argument('--notes-file')).read_text(), draft=True,
                                    immutable=False, prerelease=False, assets=[])
            if scenario.startswith('release-id:'):
                state['release']['id'] = json.loads(scenario.split(':', 1)[1])
            done(1 if scenario == 'lost-create-response' else 0)
        if args[:2] == ['release', 'edit']:
            assert args[2] == environ['TAG'] and '--draft=false' in args
            assert state['release']['draft']
            assert len(state['release']['assets']) == int(environ.get('MODEL_ASSETS', '5'))
            record('publish')
            state['release'].update(draft=False, immutable=True)
            done(1 if scenario == 'lost-publish-response' else 0)
        raise AssertionError('Unexpected gh operation')
    assert tool == 'curl', 'Unexpected tool'
    url = urlsplit(args[-1])
    if url.netloc == 'ghcr.io':
        assert url.scheme == 'https'
        if url.path == '/token':
            done(output='{"token":"SENTINEL"}')
        record('alias:' + url.path)
        done(output='Docker-Content-Digest: ' + state['aliases'][url.path] + '\r\n')
    output = Path(argument('--output'))
    if '--data-binary' in args:
        record('upload-request')
        path.write_text(json.dumps(state))
        assert url.scheme == 'https' and url.netloc == 'uploads.github.com'
        assert url.path == '/repos/snaraj/obsync/releases/42/assets'
        name = parse_qs(url.query)['name'][0]
        assert not any(item['name'] == name for item in state['release']['assets'])
        assert state['release']['draft'] and not state['release']['immutable']
        record('upload:' + name)
        if scenario == 'upload-refused' and name == 'styles.css':
            output.write_text('{}'); done(22)
        data = Path(argument('--data-binary')[1:]).read_bytes()
        content_type = next(value.split(': ', 1)[1] for value in args if value.startswith('Content-Type: '))
        file_digest = 'sha256:' + hashlib.sha256(data).hexdigest()
        asset = dict(name=name, uploader=actor, state='uploaded', size=len(data),
                     digest=file_digest, content_type=content_type,
                     url='https://api.github.com/model-assets/' + name)
        if scenario == 'foreign-digest' and name == 'main.js':
            asset['digest'] = 'sha256:' + 'f' * 64
        state['release']['assets'].append(asset)
        state['files'][name] = base64.b64encode(data).decode()
        output.write_text(json.dumps(asset)); done()
    assert url.scheme == 'https' and url.netloc == 'api.github.com'
    if url.path.startswith('/model-assets/'):
        name = url.path.rsplit('/', 1)[1]
        record('download:' + name)
        data = base64.b64decode(state['files'][name])
        if (scenario == 'changed-download' and name == 'main.js') or scenario == 'changed:' + name:
            data += b'changed'
        output.write_bytes(data); done()
    if url.path == '/repos/snaraj/obsync/releases/tags/' + environ['TAG']:
        record('read-release')
        release = state['release']
        # GitHub's by-tag endpoint does not resolve an unpublished draft.
        present = release is not None and not release['draft']
        output.write_text(json.dumps(release if present else {}))
        done(output='200' if present else '404')
    if url.path == '/repos/snaraj/obsync/releases' and url.query == 'per_page=100':
        record('list-releases')
        output.write_text(json.dumps([] if state['release'] is None else [state['release']]))
        done(output='200')
    raise AssertionError('Unexpected REST operation')


class Answered(Exception):
    """How `model` ends a call: the stand-in's exit status and what it prints."""


def answer(connection, environ):
    """Answer one shell's stand-ins until every process holding its end is gone.

    The steps make these calls one at a time, so one socket pair serves a shell.
    """
    asked = b''
    with connection:
        while received := connection.recv(1 << 16):
            asked += received
            count, *fields = asked.split(b'\0')
            if len(fields) < 2 or len(fields) < int(count) + 2:
                continue  # the rest of this call is still on its way
            asked = b''
            tool, *args = map(os.fsdecode, fields[:-1])
            try:
                model(tool, args, environ)
            except Answered as reply:
                (status, output), stream = reply.args, 1
            except Exception:  # a call the model refuses: say so on the shell's stderr
                status, output, stream = 1, traceback.format_exc(), 2
            printed = output.encode()
            connection.sendall(b'%d %d %d\n' % (status, stream, len(printed)) + printed)


class NativePublicationSteps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        document = miniyaml.load_one(WORKFLOW.read_text())
        cls.steps = {step.get('name'): step for job in document['jobs'].values()
                     for step in job.get('steps', [])}
        for name in ['bash', 'jq', 'python3', 'sha256sum']:
            if shutil.which(name) is None:
                raise AssertionError(f'{name} is required for the real publication shell')
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.ledgers = Path(directory.name)
        cls.source_ledger.cache_clear()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        bins, temp, files = [self.root / name for name in ['bin', 'temp', 'files']]
        for path in [bins, temp, files]:
            path.mkdir()
        for name in ['gh', 'curl', 'sleep', 'cosign', 'trivy', 'docker']:
            path = bins / name
            path.write_text(STAND_IN)
            path.chmod(0o755)
        self.bins, self.temp, self.files = bins, temp, files
        self.state = self.root / 'state.json'
        self.stage(VERSION)

    def stage(self, version):
        """One release's bytes, manifest and step environment.

        Parameterised by version because the release-body format turns over at
        1.0.0: a fixture below the boundary cannot exercise the `--changelog`
        argument at all, which is how three wiring mutants survived.
        """
        data = bundle(version)
        archive = self.root / f'obsync-plugin-{version}.zip'
        archive.write_bytes(data)
        for name in contract.PLUGIN_FILES:
            (self.files / name).write_bytes(zipfile.ZipFile(io.BytesIO(data)).read(name))
        args = manifest_arguments(version=version, plugin_digest=digest(data), plugin_bundle=data)
        # The `server-dist` export of each platform, as the docker model hands
        # it out, and from 1.1.4 on the archives packed from it.
        trees, server = self.root / f'server-trees-{version}', {}
        for platform in contract.RELEASE_MANIFEST_PLATFORMS:
            shutil.copytree(server_tree(self.root, platform, data), trees / platform.replace('/', '-'),
                            dirs_exist_ok=True)
        if contract.Version.parse(version).server_archives:
            args['server_archives'] = {
                platform: contract.build_server_archive(trees / platform.replace('/', '-'), version, platform)
                for platform in contract.RELEASE_MANIFEST_PLATFORMS}
            for platform, packed in args['server_archives'].items():
                path = self.root / contract.server_archive_asset_name(version, platform)
                path.write_bytes(packed)
                server['SERVER_' + platform.split('/')[1].upper()] = str(path)
            server['MODEL_ASSETS'] = '7'
        evidence = self.root / f'obsync-{version}-release-manifest.json'
        evidence.write_bytes(contract._canonical_json(contract.build_release_manifest(**args)))
        self.state.write_text(json.dumps(dict(release=None, files={}, calls=[])))
        self.env = dict(PATH=f'{self.bins}{os.pathsep}{os.environ["PATH"]}', LANG='C',
                        RUNNER_TEMP=str(self.temp), MODEL_STATE=str(self.state),
                        GH_TOKEN='SENTINEL', GITHUB_API_URL='https://api.github.com',
                        GITHUB_REPOSITORY='snaraj/obsync', SOURCE_SHA=args['source_sha'],
                        MAIN_RUN_ID=str(args['main_run_id']), VERSION=version, TAG=version,
                        IMAGE=args['image'], CHART=args['chart'], IMAGE_DIGEST=args['image_digest'],
                        CHART_DIGEST=args['chart_digest'], PLUGIN_DIGEST=digest(data),
                        PLUGIN_PATH=str(archive), PLUGIN_DIRECTORY=str(self.files),
                        MANIFEST_PATH=str(evidence), SERVER_TREES=str(trees), **server)
        return self.env

    def stage_server(self):
        """A 1.1.4 release, published from a source whose changelog has its entry."""
        self.stage(SERVER_VERSION)
        source = self.root / 'source'
        (source / 'scripts/ci').mkdir(parents=True)
        shutil.copy2(ROOT / 'scripts/ci/release_contract.py', source / 'scripts/ci')
        shutil.copy2(ROOT / 'scripts/ci/cli_package_contract.py', source / 'scripts/ci')
        (source / 'CHANGELOG.md').write_text(locks(SERVER_VERSION, ['1.1.3'])['CHANGELOG.md'])
        return source

    def shell(self, command, environ, **options):
        """Run one real shell, answering its stand-ins from this process."""
        ours, theirs = socket.socketpair()
        answering = threading.Thread(target=answer, args=(ours, environ))
        answering.start()
        try:
            return subprocess.run(command, env={**environ, 'MODEL_FD': str(theirs.fileno())},
                                  pass_fds=[theirs.fileno()], capture_output=True, text=True, timeout=30, **options)
        finally:
            theirs.close()  # the last copy, once the shell is gone, so `answer` returns
            answering.join()

    def run_step(self, scenario='', cwd=ROOT):
        step = self.steps['Stage, verify, and publish the exact GitHub release']
        return self.shell(['bash', '--noprofile', '--norc', '-e'], {**self.env, 'MODEL_SCENARIO': scenario},
                          input=step['run'], cwd=cwd)

    def run_named(self, name, output, cwd=ROOT):
        return self.shell(['bash', '-e'], {**self.env, 'GITHUB_OUTPUT': str(output)},
                          input=self.steps[name]['run'], cwd=cwd)

    def test_a_server_release_publishes_and_reads_back_all_seven_assets(self):
        source = self.stage_server()
        result = self.run_step(cwd=source)
        self.assertEqual(result.returncode, 0, result.stderr)
        release = json.loads(self.state.read_text())['release']
        calls = json.loads(self.state.read_text())['calls']
        self.assertTrue(release['immutable'])
        self.assertEqual(len([call for call in calls[:calls.index('publish')]
                              if call.startswith('download:')]), 7)
        archives = {asset['name']: asset['content_type'] for asset in release['assets']
                    if asset['name'].endswith('.tar.gz')}
        self.assertEqual(archives, {contract.server_archive_asset_name(SERVER_VERSION, platform): 'application/gzip'
                                    for platform in contract.RELEASE_MANIFEST_PLATFORMS})
        for platform in contract.RELEASE_MANIFEST_PLATFORMS:
            self.assertIn(f'| Server ({platform}) |', release['body'])

    def test_a_changed_or_missing_archive_never_publishes(self):
        name = contract.server_archive_asset_name(SERVER_VERSION, 'linux/arm64')
        for scenario, drop in (('changed:' + name, None), ('', 'SERVER_ARM64'), ('', 'SERVER_AMD64')):
            with self.subTest(scenario=scenario, drop=drop):
                source = self.stage_server()
                if drop:
                    self.env[drop] = ''
                result = self.run_step(scenario, cwd=source)
                self.assertNotEqual(result.returncode, 0)
                state = json.loads(self.state.read_text())
                self.assertNotIn('publish', state['calls'])
                shutil.rmtree(source)

    def test_archives_cannot_join_a_release_before_the_boundary(self):
        self.stage('1.0.1')
        packed = self.root / 'early.tar.gz'
        packed.write_bytes(contract.build_server_archive(
            Path(self.env['SERVER_TREES']) / 'linux-amd64', '1.0.1', 'linux/amd64'))
        self.env.update(SERVER_AMD64=str(packed), SERVER_ARM64=str(packed))
        result = self.run_step()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('predates the server archives', result.stderr)
        self.assertEqual(json.loads(self.state.read_text())['calls'], [])

    def test_the_server_export_is_reproducible_and_feeds_the_same_publication(self):
        source = self.stage_server()
        exported = []
        for attempt in range(2):
            output = self.root / f'server-output-{attempt}'
            result = self.run_named('Export the static server archives from the image build', output)
            self.assertEqual(result.returncode, 0, result.stderr)
            exported.append(dict(line.split('=', 1) for line in output.read_text().splitlines()))
        self.assertEqual(sorted(exported[0]), ['amd64', 'arm64'])
        self.assertEqual(exported[0], exported[1])
        self.assertEqual([call for call in json.loads(self.state.read_text())['calls']
                          if call.startswith('export-server:')],
                         ['export-server:linux/amd64', 'export-server:linux/arm64'] * 2)
        packed = {arch: Path(path).read_bytes() for arch, path in exported[1].items()}
        for arch, path in exported[1].items():
            self.assertEqual(Path(path).name, f'obsync-server-{SERVER_VERSION}-linux-{arch}.tar.gz')
            self.assertEqual(packed[arch], Path(self.env['SERVER_' + arch.upper()]).read_bytes(),
                             'the step packs what the contract packs, byte for byte')
        self.env.update(SERVER_AMD64=exported[1]['amd64'], SERVER_ARM64=exported[1]['arm64'])
        output = self.root / 'manifest-output'
        result = self.run_named('Build the deterministic release evidence manifest', output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.env['MANIFEST_PATH'] = dict(line.split('=', 1) for line in output.read_text().splitlines())['path']
        self.assertEqual(self.run_step(cwd=source).returncode, 0)
        state = json.loads(self.state.read_text())
        for arch, data in packed.items():
            self.assertEqual(base64.b64decode(state['files'][Path(exported[1][arch]).name]), data)

    def test_absent_release_is_sealed_only_after_all_five_byte_readbacks(self):
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads(self.state.read_text())
        self.assertTrue(state['release']['immutable'])
        calls = state['calls']
        before_publish = calls[:calls.index('publish')]
        self.assertEqual(len([call for call in before_publish if call.startswith('download:')]), 5)
        self.assertEqual(len([call for call in calls if call.startswith('download:')]), 10)
        self.assertEqual(calls.count('publish'), 1)

    def test_exported_bundle_and_files_feed_the_same_publication(self):
        output = self.root / 'export-output'
        result = self.run_named('Export the plugin bundle from the image build', output)
        self.assertEqual(result.returncode, 0, result.stderr)
        exported = dict(line.split('=', 1) for line in output.read_text().splitlines())
        self.env.update(PLUGIN_PATH=exported['path'], PLUGIN_DIRECTORY=exported['directory'],
                        PLUGIN_DIGEST=exported['digest'])
        output.unlink()
        result = self.run_named('Build the deterministic release evidence manifest', output)
        self.assertEqual(result.returncode, 0, result.stderr)
        generated = dict(line.split('=', 1) for line in output.read_text().splitlines())
        self.env['MANIFEST_PATH'] = generated['path']
        stage = self.steps['Stage, verify, and publish the exact GitHub release']
        self.assertEqual(stage['env']['PLUGIN_DIRECTORY'], '${{ steps.plugin.outputs.directory }}')
        self.assertEqual(self.run_step().returncode, 0)
        state = json.loads(self.state.read_text())
        for name in contract.PLUGIN_FILES:
            self.assertEqual(base64.b64decode(state['files'][name]),
                             (Path(exported['directory']) / name).read_bytes())

    def test_a_release_after_1_0_0_publishes_a_changelog_led_body(self):
        """The publisher's `--changelog CHANGELOG.md`, which no fixture below
        the 1.0.0 format boundary can exercise: without it the notes command
        refuses and this step fails."""
        self.stage('1.0.1')
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        body = json.loads(self.state.read_text())['release']['body']
        entry = contract.changelog_entry((ROOT / 'CHANGELOG.md').read_text(),
                                         contract.Version(1, 0, 1))
        self.assertIn('### What changed', body)
        self.assertIn(entry, body, "this checkout's own 1.0.1 entry, not a summary of it")
        self.assertIn('<details>', body, 'the evidence is folded, not dropped')

    def test_exact_immutable_rerun_performs_no_mutation(self):
        self.assertEqual(self.run_step().returncode, 0)
        initial = json.loads(self.state.read_text())
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        later = json.loads(self.state.read_text())['calls'][len(initial['calls']):]
        self.assertFalse(any(call == 'create' or call == 'publish' or call.startswith('upload:') for call in later))

    def test_lost_create_and_publish_responses_are_resolved_from_readback(self):
        for scenario in ['lost-create-response', 'lost-publish-response']:
            with self.subTest(scenario=scenario):
                self.state.write_text(json.dumps(dict(release=None, files={}, calls=[])))
                result = self.run_step(scenario)
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = json.loads(self.state.read_text())['calls']
                self.assertEqual(calls.count('create'), 1)
                self.assertEqual(calls.count('publish'), 1)

    def test_partial_upload_foreign_digest_and_changed_bytes_never_publish(self):
        for scenario in ['upload-refused', 'foreign-digest', 'changed-download']:
            with self.subTest(scenario=scenario):
                self.state.write_text(json.dumps(dict(release=None, files={}, calls=[])))
                result = self.run_step(scenario)
                self.assertNotEqual(result.returncode, 0)
                state = json.loads(self.state.read_text())
                self.assertNotIn('publish', state['calls'])
                self.assertFalse(state['release']['immutable'])

    def test_invalid_release_ids_refuse_before_any_asset_request(self):
        for release_id in [None, True, '42', 0, -1, 1.5]:
            with self.subTest(release_id=release_id):
                self.state.write_text(json.dumps(dict(release=None, files={}, calls=[])))
                result = self.run_step('release-id:' + json.dumps(release_id))
                self.assertNotEqual(result.returncode, 0)
                calls = json.loads(self.state.read_text())['calls']
                self.assertNotIn('upload-request', calls)
                self.assertNotIn('publish', calls)

    def test_image_tag_wiring_remains_separate_from_the_native_release_tag(self):
        image_state = self.steps['Classify an absent, complete, or burned image tag']
        self.assertEqual(image_state['env']['TAG'], '${{ steps.release.outputs.image_tag }}')
        builds = [step for step in self.steps.values()
                  if str(step.get('uses', '')).startswith('docker/build-push-action@')]
        self.assertEqual(len(builds), 1)
        self.assertIn('${{ steps.release.outputs.image_tag }}', builds[0]['with']['tags'])
        output = self.root / 'output'
        result = self.run_named('Read the release locks', output)
        self.assertEqual(result.returncode, 0, result.stderr)
        values = dict(line.split('=', 1) for line in output.read_text().splitlines())
        version = (ROOT / 'VERSION').read_text().strip()
        self.assertEqual(values, dict(version=version, tag=version, image_tag='v' + version))

    @classmethod
    @functools.cache
    def source_ledger(cls, version, source_version):
        """A real source history, its release commit, changelog and commit date.

        Built once for each pair of versions: up to a dozen commits is some 40
        git processes, and the fixed identity and dates give every build of one
        pair the same objects. Callers copy it, so no audit sees another's tree.
        """
        repo = Repository(Path(tempfile.mkdtemp(dir=cls.ledgers)))
        repo.commit({'README.md': 'fixture\n'})
        old = locks('0.1.10')
        old['plugin/manifest.json'] = old.pop('manifest.json')
        source_sha = repo.commit(old)
        changelog = old['CHANGELOG.md']
        parsed = contract.Version.parse(source_version or version)
        if not contract.Version.parse(version).legacy:
            repo.git('rm', 'plugin/manifest.json')
            # 0.1.11 is the plugin-identity boundary and the first native
            # release, so every ladder starts there. A post-1.0.0 fixture then
            # takes the two steps the release contract admits from it -- one
            # major, one patch -- rather than walking twenty patches nothing
            # reads.
            ladder = ([f'0.1.{patch}' for patch in range(11, parsed.patch + 1)]
                      if parsed <= contract.Version(1, 0, 0) else
                      ['0.1.11', '1.0.0'] + [f'1.{parsed.minor}.{patch}' for patch in
                                             range(0 if parsed.minor else 1, parsed.patch + 1)])
            history = ['0.1.10']
            for entry in ladder:
                changelog = locks(entry, list(reversed(history)))['CHANGELOG.md']
                source_sha = repo.commit(locks(entry, list(reversed(history))))
                history.append(entry)
            if parsed > contract.Version(1, 0, 0):
                # THE DRIFT THAT MAKES THE SOURCE READ MEAN SOMETHING. A later
                # commit edits the entry of an ALREADY PUBLISHED release, which
                # is exactly what a following release does to the changelog
                # under it. The audit must still re-derive the body the source
                # commit produced, so a working-tree read fails here.
                repo.commit({'CHANGELOG.md': changelog.replace(
                    f'- Entry for {parsed}.', f'- Entry for {parsed}, edited after publication.')})
        return repo.root, source_sha, changelog, repo.git('show', '-s', '--format=%cI', source_sha)

    def prepare_audit(self, version=VERSION, source_version=None):
        """A fresh copy of the source ledger and coherent, immutable release records."""
        ledger, source_sha, self.source_changelog, committed_at = self.source_ledger(version, source_version)
        source = Path(tempfile.mkdtemp(dir=self.root))
        shutil.copytree(ledger, source, dirs_exist_ok=True)
        scripts = source / 'scripts/ci'
        scripts.mkdir(parents=True)
        shutil.copy2(ROOT / 'scripts/ci/release_contract.py', scripts)
        shutil.copy2(ROOT / 'scripts/ci/cli_package_contract.py', scripts)
        shutil.copy2(ROOT / 'scripts/ci/verify-native-provenance.sh', scripts)
        data = bundle(version)
        args = {**native_arguments(data), 'source_sha': source_sha, 'version': version}
        if contract.Version.parse(version).server_archives:
            args['server_archives'] = {
                platform: contract.build_server_archive(server_tree(self.root, platform, data), version, platform)
                for platform in contract.RELEASE_MANIFEST_PLATFORMS}
        if contract.Version.parse(version).cli_archives:
            args['cli_archives'] = {platform: cli_bundle(version=version, source_sha=source_sha, platform=platform)
                                    for platform in contract.CLI_PLATFORMS}
        evidence = contract.build_release_manifest(**args)
        tag = evidence['release']['tag']
        files = {f'obsync-{tag}-release-manifest.json': contract._canonical_json(evidence),
                 f'obsync-plugin-{tag}.zip': data}
        if not contract.Version.parse(version).legacy:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                files.update({name: archive.read(name) for name in contract.PLUGIN_FILES})
        for platform, packed in args.get('server_archives', {}).items():
            files[contract.server_archive_asset_name(tag, platform)] = packed
        for platform, packed in args.get('cli_archives', {}).items():
            files[evidence['artifacts']['cli_archives'][platform]['name']] = packed
        actor = {'login': 'github-actions[bot]', 'id': 41898282}
        assets = []
        for name, content in files.items():
            content_type = ('application/zip' if name.endswith('.zip') else
                            'application/gzip' if name.endswith('.tar.gz') else
                            contract.PLUGIN_FILES.get(name, 'application/json'))
            assets.append(dict(name=name, size=len(content), digest=digest(content),
                               content_type=content_type, uploader=actor, state='uploaded',
                               url='https://api.github.com/model-assets/' + name))
        release = dict(author=actor, tag_name=tag, name='obsync ' + tag,
                       body=contract.build_release_notes(evidence, self.source_changelog),
                       draft=False, immutable=True, prerelease=False, assets=assets)
        tag_sha = 'b' * 40
        api = 'repos/snaraj/obsync/'
        tag_record = dict(sha=tag_sha, tag=tag, message=f'Release {tag} from {source_sha}',
                          object=dict(type='commit', sha=source_sha),
                          tagger=dict(name=actor['login'],
                                      email='41898282+github-actions[bot]@users.noreply.github.com',
                                      date=committed_at))
        state = dict(release=release, calls=[], files={name: base64.b64encode(data).decode()
                                                      for name, data in files.items()},
                     api={api + 'releases/latest': release,
                          api + 'actions/runs/42': main_run_record(head_sha=source_sha),
                          api + 'git/ref/tags/' + tag: dict(ref='refs/tags/' + tag,
                                                         object=dict(type='tag', sha=tag_sha)),
                          api + 'git/tags/' + tag_sha: tag_record},
                     aliases={f'/v2/snaraj/obsync/manifests/v{version}': args['image_digest'],
                              f'/v2/snaraj/charts/obsync/manifests/{version}': args['chart_digest']},
                     signed_targets=[args['image'] + '@' + args['image_digest'],
                                     args['chart'] + '@' + args['chart_digest']])
        state['provenance'] = dict(source_sha=source_sha, files={
            name: digest(content).split(':')[1] for name, content in files.items()
            if name in contract.PLUGIN_FILES or name.endswith('.tar.gz') or name.startswith('obsync-cli-')})
        self.state.write_text(json.dumps(state))
        self.audit_root = source
        self.audit_environment = {**self.env, 'RUNNER_TEMP': tempfile.mkdtemp(dir=self.temp),
                                  'TAG': tag, 'GHCR_PASSWORD': 'SENTINEL',
                                  'GITHUB_ACTOR': actor['login'], 'GITHUB_SERVER_URL': 'https://github.com',
                                  'GITHUB_STEP_SUMMARY': str(source / 'summary')}

    def run_audit(self, scenario=''):
        document = miniyaml.load_one((ROOT / '.github/workflows/release-audit.yml').read_text())
        step = document['jobs']['audit']['steps'][-1]
        return self.shell(['bash', '--noprofile', '--norc', '-e'],
                          {**self.audit_environment, 'MODEL_SCENARIO': scenario},
                          input=step['run'], cwd=self.audit_root)

    def test_read_only_audit_revalidates_legacy_and_native_releases(self):
        for version in ['0.1.10', VERSION, '0.1.14', '0.1.15']:
            with self.subTest(version=version):
                self.prepare_audit(version)
                result = self.run_audit()
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = json.loads(self.state.read_text())['calls']
                self.assertEqual(len([call for call in calls if call.startswith('download:')]),
                                 2 if version == '0.1.10' else 5)
                self.assertEqual(len([call for call in calls if call.startswith('cosign:')]), 2)
                self.assertEqual(len([call for call in calls if call.startswith('trivy:')]), 1)
                self.assertEqual([call for call in calls if call.startswith('attestation:')],
                                 ['attestation:' + name for name in contract.PLUGIN_FILES] if version == '0.1.15' else [])

    @staticmethod
    def archives(version):
        """The server archives a release of `version` carries, and its CLI packages."""
        return ([contract.server_archive_asset_name(version, platform)
                 for platform in contract.RELEASE_MANIFEST_PLATFORMS],
                [f'obsync-cli-{version}-{platform}.zip' for platform in contract.CLI_PLATFORMS]
                if contract.Version.parse(version).cli_archives else [])

    # The next four are one claim over 26 audits. They are four tests because
    # run_python_tests.py never divides a test, and the worker that drew all 26
    # audits would finish long after the others.
    def test_the_audit_rebinds_server_and_cli_archives(self):
        for version in (SERVER_VERSION, '1.1.6'):
            servers, clients = self.archives(version)
            names = servers + clients
            self.prepare_audit(version)
            result = self.run_audit()
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = json.loads(self.state.read_text())['calls']
            self.assertEqual(len([call for call in calls if call.startswith('download:')]), 5 + len(names))
            self.assertEqual([call for call in calls if call.startswith('attestation:')],
                             ['attestation:' + name for name in [*contract.PLUGIN_FILES, *names]])

    def refuses_each_archive(self, fault, reached):
        for version in (SERVER_VERSION, '1.1.6'):
            for name in sum(self.archives(version), []):
                with self.subTest(version=version, scenario=fault + name):
                    self.prepare_audit(version)
                    self.assertNotEqual(self.run_audit(fault + name).returncode, 0)
                    calls = json.loads(self.state.read_text())['calls']
                    self.assertIn(reached + name, calls)
                    self.assertFalse(any(call.startswith('cosign:') for call in calls))

    def test_the_audit_refuses_each_changed_archive(self):
        self.refuses_each_archive('changed:', 'download:')

    def test_the_audit_refuses_each_unattested_archive(self):
        self.refuses_each_archive('attestation:', 'attestation:')

    def test_the_audit_refuses_a_missing_or_duplicate_cli_archive(self):
        for name in self.archives('1.1.6')[1]:
            for change in ('missing', 'duplicate'):
                with self.subTest(member=name, change=change):
                    self.prepare_audit('1.1.6')
                    state = json.loads(self.state.read_text())
                    release = state['api']['repos/snaraj/obsync/releases/latest']
                    selected = next(asset for asset in release['assets'] if asset['name'] == name)
                    if change == 'missing':
                        release['assets'].remove(selected)
                    else:
                        release['assets'].append(dict(selected))
                    self.state.write_text(json.dumps(state))
                    self.assertNotEqual(self.run_audit().returncode, 0)
                    calls = json.loads(self.state.read_text())['calls']
                    self.assertFalse(any(call.startswith('cosign:') for call in calls))

    def test_the_audit_of_a_release_after_1_0_0_reads_the_source_commit_changelog(self):
        """The three wiring mutants this closes: the audit dropping
        `--changelog`, the audit reading the working tree instead of `git show
        <source_sha>:CHANGELOG.md`, and the publisher dropping `--changelog`
        (that one in `test_a_release_after_1_0_0_publishes_a_changelog_led_body`).
        Every earlier fixture is <= 1.0.0, where the argument is ignored."""
        self.prepare_audit('1.0.1')
        working_tree = (self.audit_root / 'CHANGELOG.md').read_text()
        self.assertNotEqual(working_tree, self.source_changelog,
                            'the fixture drifted after publication, so the two reads differ')
        self.assertIn('### What changed', json.loads(self.state.read_text())['release']['body'])
        result = self.run_audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = json.loads(self.state.read_text())['calls']
        self.assertEqual(len([call for call in calls if call.startswith('download:')]), 5)
        self.assertEqual([call for call in calls if call.startswith('attestation:')],
                         ['attestation:' + name for name in contract.PLUGIN_FILES])

    def test_new_release_audit_refuses_missing_native_build_provenance(self):
        for member in contract.PLUGIN_FILES:
            with self.subTest(member=member):
                self.prepare_audit('0.1.15')
                result = self.run_audit('attestation:' + member)
                self.assertNotEqual(result.returncode, 0)
                calls = json.loads(self.state.read_text())['calls']
                self.assertIn('attestation:' + member, calls)
                self.assertFalse(any(call.startswith('cosign:') for call in calls))

    def test_native_verifier_binds_each_exported_file_and_propagates_refusals(self):
        self.prepare_audit('1.1.6')
        state = json.loads(self.state.read_text())
        directory = Path(self.env['PLUGIN_DIRECTORY'])
        for member in contract.PLUGIN_FILES:
            (directory / member).write_bytes(base64.b64decode(state['files'][member]))
        archives = self.root / 'verifier-archives'
        archives.mkdir()
        server = [contract.server_archive_asset_name('1.1.6', platform)
                  for platform in contract.RELEASE_MANIFEST_PLATFORMS]
        clients = [f'obsync-cli-1.1.6-{platform}.zip' for platform in contract.CLI_PLATFORMS]
        for name in [*server, *clients]:
            (archives / name).write_bytes(base64.b64decode(state['files'][name]))
        self.env.update(SERVER_ARCHIVES=' '.join(str(archives / name) for name in server),
                        CLI_ARCHIVES=str(archives))
        members = [*contract.PLUGIN_FILES, *server, *clients]
        proof = self.root / 'build-bundle.json'
        proof.write_text('SENTINEL-BUILD-BUNDLE')
        verify = self.steps['Verify the native build provenance before release publication']
        result = self.shell(['bash', '-e'], {**self.env, 'SOURCE_SHA': state['provenance']['source_sha'],
                                             'ATTESTATION_BUNDLE': str(proof)}, input=verify['run'], cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.state.read_text())['calls'],
                         ['attestation:' + name for name in members])
        command = ['bash', str(ROOT / 'scripts/ci/verify-native-provenance.sh'),
                   str(directory), state['provenance']['source_sha'], str(proof)]
        for scenario in ['', *['attestation:' + member for member in members]]:
            with self.subTest(scenario=scenario):
                result = self.shell(command, {**self.env, 'MODEL_SCENARIO': scenario})
                self.assertEqual(result.returncode == 0, not scenario, result.stderr)
        for name in clients:
            path = archives / name
            for change in ('missing', 'duplicate'):
                with self.subTest(member=name, change=change):
                    held = path.with_suffix('.held')
                    duplicate = archives / name.replace('1.1.6', '0.0.0')
                    if change == 'missing':
                        path.rename(held)
                    else:
                        shutil.copyfile(path, duplicate)
                    before = json.loads(self.state.read_text())['calls']
                    result = self.shell(command, self.env)
                    if change == 'missing':
                        held.rename(path)
                    else:
                        duplicate.unlink()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(json.loads(self.state.read_text())['calls'], before)
        for source, repository in [('invalid', 'snaraj/obsync'), (state['provenance']['source_sha'], 'other/repo')]:
            before = json.loads(self.state.read_text())['calls']
            command[3] = source
            result = self.shell(command, {**self.env, 'GITHUB_REPOSITORY': repository})
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(self.state.read_text())['calls'], before)
        command[3] = 'f' * 40
        self.assertNotEqual(self.shell(command, self.env).returncode, 0)
        command[3] = state['provenance']['source_sha']
        proof.write_text('')
        before = json.loads(self.state.read_text())['calls']
        self.assertNotEqual(self.shell(command, self.env).returncode, 0)
        self.assertEqual(json.loads(self.state.read_text())['calls'], before)

    def test_native_verifier_arguments_reach_the_real_gh_bundle_parser(self):
        # A local malformed bundle makes real gh stop after argument admission.
        # This proves CLI compatibility, not cryptography; a custom local root
        # and empty gh configuration keep this probe offline and credential-free.
        gh = shutil.which('gh')
        self.assertIsNotNone(gh, 'GitHub CLI is required for the native verifier argument regression')
        directory = self.root / 'parser-native'
        directory.mkdir()
        for member in contract.PLUGIN_FILES:
            (directory / member).write_text('PARSER-SENTINEL')
        proof = self.root / 'parser-bundle.json'
        proof.write_text('PARSER-SENTINEL')
        trusted = self.root / 'parser-root.json'
        trusted.write_text('{}')
        bins = self.root / 'real-cli'
        bins.mkdir()
        wrapper = bins / 'gh'
        wrapper.write_text('#!/bin/sh\nexec ' + shlex.quote(gh) + ' "$@" --custom-trusted-root ' +
                           shlex.quote(str(trusted)) + '\n')
        wrapper.chmod(0o755)
        config = self.root / 'empty-gh-config'
        config.mkdir()
        result = subprocess.run(['bash', str(ROOT / 'scripts/ci/verify-native-provenance.sh'),
                                 str(directory), 'a' * 40, str(proof)],
                                env={**os.environ, 'PATH': str(bins) + os.pathsep + os.environ['PATH'],
                                     'GITHUB_REPOSITORY': 'snaraj/obsync', 'GH_CONFIG_DIR': str(config),
                                     'GH_TOKEN': '', 'GITHUB_TOKEN': ''},
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('bundle content could not be parsed', result.stderr)
        self.assertNotIn('mutually exclusive', result.stderr)

    def test_native_provenance_is_mandatory_between_export_and_release(self):
        document = miniyaml.load_one(WORKFLOW.read_text())
        publish = document['jobs']['publish']
        self.assertEqual(publish['permissions'], {'actions': 'read', 'contents': 'write', 'packages': 'write',
                                                  'id-token': 'write', 'attestations': 'write'})
        steps = publish['steps']
        attest = self.steps['Attest the native plugin build and server archives']
        self.assertEqual(attest['uses'], 'actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6')
        self.assertEqual([line.strip() for line in attest['with']['subject-path'].splitlines()],
                         ['${{ steps.plugin.outputs.directory }}/' + name for name in contract.PLUGIN_FILES]
                         + ['${{ steps.server.outputs.amd64 }}', '${{ steps.server.outputs.arm64 }}',
                            '${{ steps.cli.outputs.path }}/*.zip'])
        self.assertEqual({key: value for key, value in attest['with'].items() if key != 'subject-path'},
                         {'create-storage-record': False, 'push-to-registry': False})
        verify = self.steps['Verify the native build provenance before release publication']
        self.assertEqual(verify['env'], {
            'GH_TOKEN': '${{ secrets.GITHUB_TOKEN }}',
            'PLUGIN_DIRECTORY': '${{ steps.plugin.outputs.directory }}',
            'SERVER_ARCHIVES': '${{ steps.server.outputs.amd64 }} ${{ steps.server.outputs.arm64 }}',
            'CLI_ARCHIVES': '${{ steps.cli.outputs.path }}',
            'ATTESTATION_BUNDLE': '${{ steps.native_attestation.outputs.bundle-path }}'})
        export = self.steps['Export the plugin bundle from the image build']
        server = self.steps['Export the static server archives from the image build']
        cli = self.steps['Acquire the exact native archives accepted on protected main']
        self.assertIn('gh run download "${CLI_RUN_ID}"', cli['run'])
        self.assertEqual(cli['env']['CLI_RUN_ID'], '${{ needs.authorize.outputs.cli_run_id }}')
        self.assertIn('cli_archive_record(stream.read(CLI_MAX_BYTES + 1), version, source, platform)', cli['run'])
        self.assertIn('{p.name for p in root.iterdir()} != set(expected)', cli['run'])
        for step in [server, cli, attest, verify]:
            self.assertNotIn('if', step)
            self.assertNotIn('continue-on-error', step)
        release = self.steps['Stage, verify, and publish the exact GitHub release']
        manifest = self.steps['Build the deterministic release evidence manifest']
        for step in [manifest, release]:
            self.assertEqual(step['env']['CLI_PATH'], '${{ steps.cli.outputs.path }}')
            self.assertIn('--cli-archives "${CLI_PATH}"', step['run'])
            self.assertEqual({key: step['env'][key] for key in ('SERVER_AMD64', 'SERVER_ARM64')},
                             {'SERVER_AMD64': '${{ steps.server.outputs.amd64 }}',
                              'SERVER_ARM64': '${{ steps.server.outputs.arm64 }}'})
        self.assertLess(steps.index(export), steps.index(server))
        self.assertLess(steps.index(server), steps.index(attest))
        self.assertLess(steps.index(server), steps.index(cli))
        self.assertLess(steps.index(cli), steps.index(attest))
        self.assertLess(steps.index(attest), steps.index(verify))
        self.assertLess(steps.index(verify), steps.index(release))
        self.assertEqual(steps[-1]['name'], 'Re-bind the immutable Release to the exact annotated tag')
        bind = self.steps['Bind protected workflow, authorized checkout, and committed locks']
        self.assertIn('--workflow-sha "${GITHUB_SHA}"', bind['run'])
        self.assertLess(steps.index(bind), steps.index(self.steps['Create or verify the exact annotated tag']))

    def test_audit_refuses_changed_native_bytes_and_a_coherent_but_wrong_source_version(self):
        for member in contract.PLUGIN_FILES:
            with self.subTest(member=member):
                self.prepare_audit()
                self.assertNotEqual(self.run_audit('changed:' + member).returncode, 0)
        self.prepare_audit('0.1.12', source_version=VERSION)
        self.assertNotEqual(self.run_audit().returncode, 0)


if __name__ == '__main__':
    unittest.main()
