#!/usr/bin/env python3
"""Exercise real addon builds and release gates; portal HTTP responses are simulated."""
import hashlib
import io
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch
import zipfile

import publish_mod
import release_metadata
from release_notes import NOTES, SEPARATOR, next_patch, note_files
import validate_package

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tower-release-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'source'
        shutil.copytree(ROOT, self.root, ignore=shutil.ignore_patterns('.git', 'build', '__pycache__'))
        # Stable/upload tests need the last released state even when this suite
        # runs on an ordinary PR containing pending notes. The lifecycle test
        # explicitly adds contributions and exercises their real package path.
        notes = self.root / NOTES
        if notes.is_dir():
            shutil.rmtree(notes)
        # Keep historical date assertions independent of the current release date.
        history = self.root / 'changelog.txt'
        sections = history.read_text().split(SEPARATOR)
        for index, day in [(1, '2026-12-06'), (2, '2026-11-02')]:
            lines = sections[index].splitlines(keepends=True)
            lines[1] = f'Date: {day}\n'
            sections[index] = ''.join(lines)
        history.write_text(SEPARATOR.join(sections))
        release_metadata.write_info_date(self.root, '2026-12-06', release_metadata.LAYOUT)
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        subprocess.run(['git', 'add', '.'], cwd=self.root, check=True)
        self.out = self.root / 'build/dist'
        self.version = json.loads((self.root / 'info.json').read_text())['version']
        self.tag = 'v' + self.version
        self.archive = self.out / f'SchallPickupTowerContinued_{self.version}.zip'
        self.addCleanup(patch.stopall)
        patch.object(validate_package, 'ROOT', self.root).start()
        patch.object(publish_mod, 'ROOT', self.root).start()

    def build(self, *args):
        subprocess.run([sys.executable, 'tools/package.py', *args],
                       cwd=self.root, check=True, capture_output=True)

    def bump(self, version):
        info = self.root / 'info.json'
        data = json.loads(info.read_text())
        data['version'] = version
        info.write_text(json.dumps(data))
        (self.root / '.github/version.txt').write_text(version + '\n')
        (self.root / '.github/release-please-manifest.json').write_text(json.dumps({'.': version}))

    def dated_history(self):
        changelog = self.root / 'changelog.txt'
        lines = changelog.read_text().splitlines(keepends=True)
        if not lines[2].startswith('Date: '):
            lines.insert(2, 'Date: 2026-12-05\n')
            changelog.write_text(''.join(lines))
        return changelog.read_bytes()

    def test_stable_archive_is_reproducible_and_leaves_sources_unchanged(self):
        originals = {name: (self.root / name).read_bytes()
                     for name in ['info.json', 'changelog.txt', '.github/release-please-manifest.json',
                                  'README.md']}
        self.build()
        validate_package.validate(self.out, tag=self.tag)
        stable_hash = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.build()
        self.assertEqual(hashlib.sha256(self.archive.read_bytes()).hexdigest(), stable_hash)
        with zipfile.ZipFile(self.archive) as archive:
            prefix = self.archive.stem + '/'
            self.assertNotIn(prefix + 'README.md', archive.namelist())
            for asset in ['thumbnail.png', 'graphics/icons/pickup-tower.png',
                          'graphics/entity/pickup-tower-sheet.png', 'license.txt']:
                self.assertEqual(archive.read(prefix + asset), (self.root / asset).read_bytes())
        for name, content in originals.items():
            self.assertEqual((self.root / name).read_bytes(), content)

    def test_wrong_tag_and_changelog_version_block_a_release(self):
        self.build()
        with self.assertRaisesRegex(ValueError, 'Stable tag'):
            validate_package.validate(self.out, tag='v65535.0.0')
        notes = self.root / 'changelog.txt'
        notes.write_text(notes.read_text().replace('Version: ' + self.version, 'Version: 65535.0.0', 1))
        self.build()
        with self.assertRaisesRegex(ValueError, 'top section'):
            validate_package.validate(self.out, tag=self.tag)

    def test_version_records_must_match(self):
        (self.root / '.github/version.txt').write_text('12.34.56\n')
        self.build()
        with self.assertRaisesRegex(ValueError, 'versions must match'):
            validate_package.validate(self.out)

    def test_factorio_changelog_grammar_rejects_bad_release_notes(self):
        good = '-' * 99 + '\nVersion: 0.1.1\n  Bugfixes:\n    - Fixed landing.\n'
        validate_package.validate_changelog(good, '0.1.1')
        cases = [
            good.replace('-' * 99, '-' * 98),
            good.replace('\nVersion', '\n\nVersion'),
            good.replace('0.1.1', '0.1.1.1'),
            good.replace('0.1.1', '0.1.1-preview'),
            good.replace('0.1.1', '0.1.65536'),
            good.replace('0.1.1', '0.0.0'),
            good.replace('  Bugfixes:', '\tBugfixes:'),
            good.replace('landing.', 'landing. '),
            good.replace('  Bugfixes:\n', ''),
            good + good,
            good + '    - Fixed landing.\n',
        ]
        for text in cases:
            with self.subTest(text=text), self.assertRaises(ValueError):
                validate_package.validate_changelog(text, '0.1.1')

    def test_corrupt_zip_metadata_is_rejected_even_with_a_matching_checksum(self):
        self.build()
        with zipfile.ZipFile(self.archive) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        files[f'SchallPickupTowerContinued_{self.version}/info.json'] = b'{}'
        with zipfile.ZipFile(self.archive, 'w') as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        checksum = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        (self.out / 'SHA256SUMS').write_text(f'{checksum}  {self.archive.name}\n')
        with self.assertRaisesRegex(ValueError, 'differs from source'):
            validate_package.validate(self.out)

    def portal_release(self):
        return {'releases': [{
            'version': self.version, 'file_name': self.archive.name,
            'sha1': hashlib.sha1(self.archive.read_bytes()).hexdigest(),
        }]}

    def test_portal_upload_and_retry_use_the_exact_validated_zip(self):
        self.build()
        response = self.portal_release()
        with (patch.object(publish_mod, 'find_mod', side_effect=[{'releases': []}, response]),
              patch.object(publish_mod, 'request_json', side_effect=[
                    {'upload_url': 'https://uploads.example.invalid/upload'},
                    {'success': True},
                ]) as request):
            publish_mod.publish(self.out, self.tag, 'test-key', None)
            self.assertEqual(request.call_args_list[0].args[0],
                             'https://mods.factorio.com/api/v2/mods/releases/init_upload')
            self.assertEqual(request.call_args_list[1].kwargs, {'archive': self.archive})
        with (patch.object(publish_mod, 'find_mod', return_value=response),
              patch.object(publish_mod, 'request_json') as request):
            publish_mod.publish(self.out, self.tag, 'test-key', None)
            request.assert_not_called()
            response['releases'][0]['sha1'] = 'different'
            with self.assertRaisesRegex(ValueError, 'different ZIP'):
                publish_mod.publish(self.out, self.tag, 'test-key', None)
            request.assert_not_called()

    def test_upload_and_verification_bypass_the_portal_listing_cache(self):
        self.build()
        cache = {}
        listing = {'releases': []}
        upload_url = 'https://uploads.example.invalid/upload'

        def request(url, fields=None, archive=None, token=None):
            nonlocal listing
            if url.startswith(publish_mod.PORTAL + '/api/mods/'):
                return cache.setdefault(url, listing)
            if url.endswith('/init_upload'):
                return {'upload_url': upload_url}
            self.assertEqual(url, upload_url)
            self.assertEqual(archive, self.archive)
            listing = self.portal_release()
            return {'success': True}

        with (patch.object(publish_mod, 'request_json', side_effect=request),
              patch.object(publish_mod.time, 'monotonic', side_effect=[0, 61])):
            publish_mod.publish(self.out, self.tag, 'test-key', None)
        self.assertEqual(len(cache), 2)

    def test_old_tag_retry_uses_the_workflow_publisher(self):
        def git(*args):
            return subprocess.check_output([
                'git', '-c', 'user.name=Release test', '-c', 'user.email=release@example.invalid',
                '-c', 'commit.gpgSign=false', *args,
            ], cwd=self.root, text=True).strip()

        publisher = self.root / 'tools/publish_mod.py'
        updated_publisher = publisher.read_bytes()
        publisher.write_text("raise SystemExit('Ran the old tagged publisher')\n")
        git('commit', '-qam', 'old release')
        git('-c', 'tag.gpgSign=false', 'tag', self.tag)
        publisher.write_bytes(updated_publisher)
        git('commit', '-qam', 'updated publisher')
        workflow_sha = git('rev-parse', 'HEAD')
        workflow = (self.root / '.github/workflows/publish.yml').read_text()
        git('checkout', '--quiet', '--detach', self.tag)
        self.build()

        # Run the workflow's real publisher with a stubbed listing and no live credential.
        (Path(self.temp.name) / 'sitecustomize.py').write_text(textwrap.dedent("""\
            import io
            import os
            import urllib.request

            def urlopen(request, **_options):
                if not request.full_url.startswith('https://mods.factorio.com/api/mods/SchallPickupTowerContinued?fresh='):
                    raise AssertionError(request.full_url)
                return io.BytesIO(os.environ['TEST_PORTAL_LISTING'].encode())

            urllib.request.urlopen = urlopen
            """))
        section = workflow.split('      - name: Publish to Factorio when connected\n')[1].split('\n      - ', 1)[0]
        script = textwrap.dedent(section.split('        run: |\n')[1])
        result = subprocess.run(
            ['bash', '-e', '-o', 'pipefail', '-c', script], cwd=self.root, capture_output=True, text=True,
            env={**os.environ, 'GITHUB_SHA': workflow_sha, 'TAG': self.tag, 'FACTORIO_API_KEY': 'test-key',
                 'PYTHONPATH': self.temp.name, 'TEST_PORTAL_LISTING': json.dumps(self.portal_release())},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Portal already has this exact release', result.stdout)

    def test_stable_publish_keeps_the_committed_refresh_date(self):
        """The ZIP uses the committed day. created_at and merged_at do not replace it."""
        for relative in ('tools/release_notes.py', 'tools/release_metadata.py', '.github/workflows/publish.yml'):
            source = (self.root / relative).read_text()
            for token in ('with_merge_date', 'stamp-merge-date', 'merged_at', 'created_at', 'createdAt'):
                self.assertNotIn(token, source, f'{relative} still mentions {token}')
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        committed = '2026-12-04'
        # #84 opened 2026-11-08. Set that day on one older section, whatever date it had.
        sections = changelog.read_text().split(SEPARATOR)
        self.assertGreaterEqual(len(sections), 3)
        older_lines = sections[2].splitlines(keepends=True)
        dated = False
        for index, line in enumerate(older_lines):
            if line.startswith('Date: '):
                older_lines[index] = 'Date: 2026-11-08\n'
                dated = True
                break
        self.assertTrue(dated)
        sections[2] = ''.join(older_lines)
        text = SEPARATOR.join(sections)
        lines = text.splitlines(keepends=True)
        self.assertTrue(lines[2].startswith('Date: '))
        lines[2] = f'Date: {committed}\n'
        changelog.write_text(''.join(lines))
        release_metadata.write_info_date(self.root, committed, release_metadata.LAYOUT)
        subprocess.run(['git', '-c', 'user.name=Release test', '-c', 'user.email=release@example.invalid',
                        '-c', 'commit.gpgSign=false', 'commit', '-qam', 'release'], cwd=self.root, check=True)
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        source_changelog = changelog.read_bytes()
        source_info = info_path.read_bytes()
        bindir = Path(self.temp.name) / 'bin'
        bindir.mkdir()
        gh = bindir / 'gh'
        # #84 opened 2026-11-08. The tagged merge is 2026-12-06 UTC. Neither day may land in the ZIP.
        gh.write_text(textwrap.dedent(f"""\
            #!/bin/sh
            case "$2" in
              "repos/jatmn/SchallPickupTowerContinued/commits/refs/tags/{self.tag}") printf '%s\\n' '{sha}' ;;
              "repos/jatmn/SchallPickupTowerContinued/commits/{sha}/pulls")
                field=$(printf '%s\\n' "$5" | sed -n 's/.*\\[\\.merge_commit_sha[[:space:]]*,[[:space:]]*\\.\\([A-Za-z0-9_]*\\)[[:space:]]*\\].*/\\1/p')
                case "$field" in
                  merged_at)
                    printf '%s\\t%s\\n' '{'0' * 40}' '2026-12-05T23:57:00Z' '{sha}' '2026-12-06T00:02:00Z'
                    ;;
                  created_at|createdAt)
                    printf '%s\\t%s\\n' '{sha}' '2026-11-08T00:39:42Z'
                    ;;
                  *)
                    echo 'publish must not ask the pulls API for a changelog date' >&2
                    exit 1
                    ;;
                esac
                ;;
              *) exit 1 ;;
            esac
            """))
        gh.chmod(0o755)
        workflow = (self.root / '.github/workflows/publish.yml').read_text()
        self.assertNotIn('stamp-merge-date', workflow)
        script = workflow.split('      - name: Build and validate the tagged addon\n')[1].split('\n      - ', 1)[0]
        script = textwrap.dedent(script.split('        run: |\n')[1])
        runner_env = {**os.environ, 'PATH': str(bindir) + os.pathsep + os.environ['PATH'],
                      'GITHUB_SHA': sha, 'GITHUB_REPOSITORY': 'jatmn/SchallPickupTowerContinued',
                      'RUNNER_TEMP': self.temp.name, 'TAG': self.tag}

        def build_release():
            subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', script],
                           cwd=self.root, env=runner_env, check=True, capture_output=True)
            return self.archive.read_bytes()

        package = build_release()
        self.assertEqual(build_release(), package)
        self.assertEqual(changelog.read_bytes(), source_changelog)
        self.assertEqual(info_path.read_bytes(), source_info)
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            packaged = archive.read(self.archive.stem + '/changelog.txt').decode()
            packed_info = json.loads(archive.read(self.archive.stem + '/info.json'))
        self.assertEqual(packaged, source_changelog.decode())
        latest = packaged.split(SEPARATOR, 2)[1]
        self.assertIn(f'Date: {committed}\n', latest)
        self.assertNotIn('Date: 2026-12-06', latest)
        self.assertNotIn('Date: 2026-11-08', latest)
        older = packaged.split(SEPARATOR, 2)[2]
        self.assertIn('Date: 2026-11-08\n', older)
        self.assertEqual(packed_info['date'], committed)

    def upload_on_portal_clock(self, clock, listing, read_seconds=0):
        """Upload, then answer verification read n with listing(n) on a simulated clock."""
        clock.update(now=0, reads=-1)  # Read -1 is the pre-upload lookup.

        def find_mod(_name):
            read = clock['reads']
            if read >= 0:
                clock['now'] += read_seconds
            clock['reads'] += 1
            return listing(read)

        def sleep(seconds):
            clock['now'] += seconds

        with (patch.object(publish_mod, 'find_mod', side_effect=find_mod),
              patch.object(publish_mod, 'request_json', side_effect=[
                    {'upload_url': 'https://uploads.example.invalid/upload'},
                    {'success': True},
                ]),
              patch.object(publish_mod.time, 'monotonic', side_effect=lambda: clock['now']),
              patch.object(publish_mod.time, 'sleep', side_effect=sleep)):
            publish_mod.publish(self.out, self.tag, 'test-key', None)

    def test_upload_waits_for_a_lagging_portal_listing(self):
        self.build()
        clock = {}
        listed = self.portal_release()
        self.upload_on_portal_clock(clock, lambda read: listed if read == 2 else {'releases': []})
        self.assertEqual((clock['reads'], clock['now']), (3, 10))
        # A listing that never appears is re-read every 5 seconds for one minute.
        with self.assertRaisesRegex(ValueError, 'verification is pending'):
            self.upload_on_portal_clock(clock, lambda read: {'releases': []})
        self.assertEqual((clock['reads'], clock['now']), (13, 60))
        # Slow reads cannot extend the window: reads start at 0 s and 50 s, none after 60 s.
        with self.assertRaisesRegex(ValueError, 'verification is pending'):
            self.upload_on_portal_clock(clock, lambda read: {'releases': []}, read_seconds=45)
        self.assertEqual((clock['reads'], clock['now']), (2, 95))
        mismatch = self.portal_release()
        mismatch['releases'][0]['sha1'] = 'different'
        with self.assertRaisesRegex(ValueError, 'different ZIP'):
            self.upload_on_portal_clock(clock, lambda read: mismatch if read >= 0 else {'releases': []})
        self.assertEqual((clock['reads'], clock['now']), (1, 0))

    def test_first_portal_publication_requires_explicit_license(self):
        self.build()
        with (patch.object(publish_mod, 'find_mod', return_value=None),
              patch.object(publish_mod, 'request_json') as request):
            with self.assertRaisesRegex(ValueError, 'FACTORIO_LICENSE_ID'):
                publish_mod.publish(self.out, self.tag, 'test-key', None)
            request.assert_not_called()
        with (patch.object(publish_mod, 'find_mod', side_effect=[None, self.portal_release()]),
              patch.object(publish_mod, 'request_json', side_effect=[
                    {'upload_url': 'https://uploads.example.invalid/upload'},
                    {'success': True},
                ]) as request):
            publish_mod.publish(self.out, self.tag, 'test-key', 'custom_123')
            self.assertTrue(request.call_args_list[0].args[0].endswith('/init_publish'))
            self.assertEqual(request.call_args_list[1].args[1]['license'], 'custom_123')

    def test_failed_upload_is_not_reported_as_published(self):
        self.build()
        with (patch.object(publish_mod, 'find_mod', return_value={'releases': []}),
              patch.object(publish_mod, 'request_json', side_effect=[
                    {'upload_url': 'https://uploads.example.invalid/upload'},
                    {'success': False},
                ])):
            with self.assertRaisesRegex(ValueError, 'rejected'):
                publish_mod.publish(self.out, self.tag, 'test-key', None)

    def test_upload_request_contains_zip_bytes_without_forwarding_api_key(self):
        self.build()
        with patch.object(publish_mod.urllib.request, 'urlopen',
                          return_value=io.BytesIO(b'{"success":true}')) as opened:
            publish_mod.request_json('https://uploads.example.invalid/upload',
                                     {'license': 'custom_123'}, archive=self.archive)
        request = opened.call_args.args[0]
        self.assertIsNone(request.get_header('Authorization'))
        self.assertIn(b'name="file"; filename="' + self.archive.name.encode() + b'"', request.data)
        self.assertIn(self.archive.read_bytes(), request.data)
        self.assertIn(b'name="license"\r\n\r\ncustom_123\r\n', request.data)

    def test_separate_pr_notes_are_combined_in_development_zip(self):
        notes = self.root / NOTES
        notes.mkdir(parents=True)
        first = notes / 'a-landing.txt'
        first.write_text('  Bugfixes:\n    - Fixed landing.\n      Saves keep their progress.\n')
        second = notes / 'b-conversion.txt'
        second.write_text('  Features:\n    - New conversion.\n  Bugfixes:\n    - Fixed water.\n')
        subprocess.run(['git', 'add', '--', str(NOTES)], cwd=self.root, check=True)
        changelog = self.root / 'changelog.txt'
        history = changelog.read_bytes()
        info = (self.root / 'info.json').read_bytes()
        major, minor, patch_number = map(int, self.version.split('.'))
        upcoming = f'{major}.{minor}.{patch_number + 1}'
        archive_path = self.out / f'SchallPickupTowerContinued_{upcoming}.zip'
        expected = (
            f"{'-' * 99}\nVersion: {upcoming}\n"
            '  Info:\n    - Development snapshot.\n'
            '  Features:\n    - New conversion.\n'
            '  Bugfixes:\n    - Fixed landing.\n      Saves keep their progress.\n    - Fixed water.\n'
        ).encode()
        self.build()
        validate_package.validate(self.out)
        with zipfile.ZipFile(archive_path) as archive:
            self.assertEqual(archive.read(f'SchallPickupTowerContinued_{upcoming}/changelog.txt'), expected + history)
            self.assertFalse(any('/changelog/unreleased/' in name for name in archive.namelist()))
        self.assertEqual(changelog.read_bytes(), history)
        self.assertEqual((self.root / 'info.json').read_bytes(), info)
        self.assertEqual(sorted(notes.iterdir()), [first, second])
        with self.assertRaisesRegex(ValueError, 'finalize pending player notes'):
            validate_package.validate(self.out, tag='v' + upcoming)

    def test_invalid_or_legacy_player_notes_fail_packaging(self):
        changelog = self.root / 'changelog.txt'
        history = changelog.read_text()
        changelog.write_text('-' * 99 + '\nVersion: Unreleased\n' + history)
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.build()
        self.assertIn(b'Move Unreleased notes to changelog/unreleased', error.exception.stderr)
        changelog.write_text(history)
        notes = self.root / NOTES
        notes.mkdir(parents=True)
        for body in ('  Bugfixes:\n', '  Bugfixes:\n      No preceding entry.\n', 'Date: 2026-10-08\n',
                     'Version: 0.1.4\n', '  Bugfixes:\n    - Trailing space. \n'):
            with self.subTest(body=body):
                (notes / 'bad.txt').write_text(body)
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    self.build()
                self.assertIn(b'bad.txt:', error.exception.stderr)

    def test_development_only_release_gets_metadata_without_ci_prose(self):
        notes = self.root / 'changelog.txt'
        history = self.dated_history().decode()
        major, minor, patch_number = map(int, self.version.split('.'))
        version = f'{major}.{minor}.{patch_number + 1}'
        self.bump(version)
        for _ in range(2):
            subprocess.run([sys.executable, 'tools/release_metadata.py', '--date', '2026-12-06'],
                           cwd=self.root, check=True, capture_output=True)
        content = notes.read_text()
        validate_package.validate_changelog(content, version)
        self.assertTrue(content.endswith(history))
        latest = content.removesuffix(history)
        self.assertIn('\nDate: 2026-12-06\n', latest)
        self.assertIn('No player-facing changes.', latest)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-06')
        snapshot = Path(self.temp.name) / 'main-notes'
        (snapshot / NOTES).mkdir(parents=True)
        (snapshot / 'changelog.txt').write_text(history)
        (snapshot / NOTES / 'landing.txt').write_text('  Changes:\n    - Added a landing note.\n')
        subprocess.run([sys.executable, 'tools/release_metadata.py', '--date', '2026-12-07',
                        '--notes-from', str(snapshot)],
                       cwd=self.root, check=True, capture_output=True)
        refreshed = notes.read_text()
        validate_package.validate_changelog(refreshed, version)
        self.assertTrue(refreshed.endswith(history))
        pending = refreshed.removesuffix(history)
        self.assertIn('\nDate: 2026-12-07\n', pending)
        self.assertNotIn('Date: 2026-12-06', pending)
        self.assertIn('Added a landing note.', pending)
        self.assertIn('Date: 2026-12-06\n', history)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')

    def test_workflow_finalizes_only_the_matching_repository_branch(self):
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root).decode().strip()

        git('config', 'user.name', 'Release test')
        git('config', 'user.email', 'release@example.invalid')
        notes = self.root / NOTES
        notes.mkdir(parents=True)
        landing = notes / 'landing.txt'
        landing.write_text('  Bugfixes:\n    - Fixed landing.\n')
        history = self.dated_history()
        git('add', '--', str(NOTES), 'changelog.txt')
        git('commit', '-qm', 'feat: test contribution')
        foreign_head = git('rev-parse', 'HEAD')
        info = self.root / 'info.json'
        major, minor, patch_number = map(int, self.version.split('.'))
        version = f'{major}.{minor}.{patch_number + 1}'
        self.bump(version)
        git('add', '.')
        git('commit', '-qm', 'chore(main): release ' + version)
        trusted_head = git('rev-parse', 'HEAD')
        branch = 'release-please--branches--main'
        git('branch', branch)
        remote = Path(self.temp.name) / 'origin.git'
        subprocess.run(['git', 'init', '--bare', '-q', str(remote)], check=True)
        git('remote', 'add', 'origin', str(remote))
        git('push', '-q', 'origin', foreign_head + ':refs/heads/main')
        git('push', '-q', 'origin', branch)
        # Only gh's read-only PR lookup is simulated; checkout, finalization,
        # package validation, commit and fast-forward push are the real workflow.
        fake_bin = Path(self.temp.name) / 'bin'
        fake_bin.mkdir()
        gh = fake_bin / 'gh'
        gh.write_text(textwrap.dedent("""\
            #!/bin/sh
            case " $* " in
              *' --state merged '*)
                # The direct listing can see the merge before GitHub Search indexes it.
                case " $* " in
                  *' --label '*) printf '[]\\n'; exit 0 ;;
                esac
                printf '[{"isCrossRepository":false,"labels":[{"name":"autorelease: tagged"}]},\
                  {"title":"%s","mergeCommit":{"oid":"%s"},"isCrossRepository":false,
                  "labels":[{"name":"autorelease: pending"}]}]\\n' \
                  "$TEST_RELEASE_TITLE" "$TEST_RELEASE_MERGE"
                ;;
              *)
                if [ -n "$TEST_FIRST_LOOKUP" ] && [ ! -e "$TEST_FIRST_LOOKUP" ]; then
                  : > "$TEST_FIRST_LOOKUP"
                elif [ -n "$TEST_PR_HEAD" ]; then
                  printf '%s\\n' "$TEST_PR_HEAD"
                fi
                ;;
            esac
            """))
        gh.chmod(0o755)
        sleep = fake_bin / 'sleep'
        sleep.write_text(textwrap.dedent("""\
            #!/bin/sh
            if [ -n "$TEST_ADVANCE_TO" ]; then
              git push -q origin "$TEST_ADVANCE_TO:refs/heads/release-please--branches--main"
            fi
            """))
        sleep.chmod(0o755)
        # The workflow runs the real metadata command. This clock makes 07:30 UTC
        # the previous Pacific day, so a shell UTC date cannot satisfy the asserts.
        (Path(self.temp.name) / 'sitecustomize.py').write_text(textwrap.dedent("""\
            import os
            import datetime as datetime_module
            _datetime = datetime_module.datetime

            class FrozenDateTime(_datetime):
                @classmethod
                def now(cls, tz=None):
                    raw = os.environ.get('TEST_CLOCK')
                    if not raw:
                        return _datetime.now(tz)
                    instant = _datetime.fromisoformat(raw)
                    if tz is not None:
                        return instant.astimezone(tz)
                    return instant

            datetime_module.datetime = FrozenDateTime
            """))
        workflow = (self.root / '.github/workflows/release.yml').read_text()
        python_path = str(self.temp.name) + os.pathsep + os.environ.get('PYTHONPATH', '')

        def run_action(name, main, head='', merge_sha='', **env):
            section = workflow.split(f'      - name: {name}\n')[1].split('\n      - ', 1)[0]
            script = textwrap.dedent(section.split('        run: |\n')[1].split('\n  publish:')[0])
            return subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', script], cwd=self.root,
                                  env={**os.environ, 'PATH': str(fake_bin) + os.pathsep + os.environ['PATH'],
                                       'PYTHONPATH': python_path,
                                       'RUNNER_TEMP': self.temp.name, 'MAIN_SHA': main, 'GITHUB_SHA': main,
                                       'TEST_PR_HEAD': head,
                                       'EXPECT_RELEASE_PR': 'false',
                                       'TEST_RELEASE_MERGE': merge_sha,
                                       'TEST_RELEASE_TITLE': f'chore(main): release {version}',
                                       'GITHUB_OUTPUT': str(Path(self.temp.name) / 'outputs'),
                                       'TEST_CLOCK': '2026-12-07T07:30:00+00:00', **env},
                                  capture_output=True)

        finalize = 'Finalize player notes on the verified release branch'
        git('checkout', '--detach', foreign_head)
        check = 'Check release metadata before creating tags'
        initial = run_action(check, foreign_head)
        if self.version == '2.1.0':
            self.assertEqual(initial.returncode, 0, initial.stderr)
            self.assertIn(b'Preparing the first release', initial.stdout)
            git('push', '-q', 'origin', foreign_head + ':refs/tags/v1.0.0')
            self.assertNotEqual(run_action(check, foreign_head).returncode, 0)
        else:
            self.assertNotEqual(initial.returncode, 0)
        # Isolate finalization checks from the ZIP produced by preflight.
        shutil.rmtree(self.out)
        run_action(finalize, foreign_head).check_returncode()
        missing = run_action(finalize, foreign_head, EXPECT_RELEASE_PR='true')
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn(b'Could not verify the release PR head', missing.stdout)
        for head, succeeds in [(foreign_head, False), (trusted_head, True)]:
            result = run_action(finalize, foreign_head, head, EXPECT_RELEASE_PR='true',
                                TEST_FIRST_LOOKUP=str(Path(self.temp.name) / 'first-lookup') if succeeds else '')
            self.assertEqual(result.returncode == 0, succeeds, result.stderr.decode())
            if not succeeds:
                self.assertEqual(git('rev-parse', branch), trusted_head)
                self.assertFalse(self.out.exists())
        published_head = git('ls-remote', 'origin', 'refs/heads/' + branch).split()[0]
        self.assertEqual(published_head, git('rev-parse', 'HEAD'))
        self.assertNotEqual(published_head, trusted_head)
        validate_package.validate(self.out, tag='v' + version)
        self.assertFalse(landing.exists())
        changelog = self.root / 'changelog.txt'
        content = changelog.read_bytes()
        self.assertTrue(content.endswith(history))
        latest = content.removesuffix(history)
        self.assertIn(b'\nDate: 2026-12-06\n', latest)
        self.assertNotIn(b'2026-12-07', latest)
        self.assertIn(b'Fixed landing.', latest)
        self.assertEqual(json.loads(info.read_text())['date'], '2026-12-06')
        # Repeating with a branch that already consumed the notes does not push a new commit.
        git('checkout', '--detach', foreign_head)
        run_action(finalize, foreign_head, published_head).check_returncode()
        self.assertEqual(git('rev-parse', 'HEAD'), published_head)
        # GitHub's PR lookup can report the next head while the branch is still moving.
        git('checkout', '--detach', published_head)
        git('commit', '--allow-empty', '-qm', 'chore: advance the release ref')
        advanced_head = git('rev-parse', 'HEAD')
        git('checkout', '--detach', foreign_head)
        run_action(finalize, foreign_head, advanced_head,
                   TEST_ADVANCE_TO=advanced_head).check_returncode()
        self.assertEqual(git('rev-parse', 'HEAD'), advanced_head)

        # Main withdraws the only note. Release Please rebuilds from the new base,
        # so the previous changelog is missing even if finalization needs a retry.
        git('checkout', '--detach', foreign_head)
        git('rm', '--', str(landing.relative_to(self.root)))
        git('commit', '-qm', 'docs: withdraw landing note')
        refreshed_main = git('rev-parse', 'HEAD')
        git('push', '-q', 'origin', refreshed_main + ':refs/heads/main')
        self.bump(version)
        git('commit', '-qam', 'chore(main): refresh release ' + version)
        bumped_head = git('rev-parse', 'HEAD')
        git('push', '-q', '--force', 'origin', 'HEAD:refs/heads/' + branch)  # Local bare remote.
        git('checkout', '--detach', foreign_head)
        stale = run_action(finalize, foreign_head, bumped_head)
        self.assertEqual(stale.returncode, 0, stale.stderr.decode() + stale.stdout.decode())
        self.assertIn(b'Main advanced', stale.stdout)
        self.assertEqual(git('ls-remote', 'origin', 'refs/heads/' + branch).split()[0], bumped_head)
        git('checkout', '--detach', refreshed_main)
        # The reported PR head is an older commit than the branch GitHub is serving,
        # so verification stops before the ancestor check.
        failed = run_action(finalize, refreshed_main, published_head)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b'Could not verify the release PR head', failed.stdout)
        self.assertEqual(git('rev-parse', 'HEAD'), refreshed_main)
        # Release Please rebuilt the branch from main, dropping the previous pending date.
        # This later Pacific day overwrites that pending section and info.json together.
        rebuilt = run_action(finalize, refreshed_main, bumped_head, TEST_CLOCK='2026-12-08T07:30:00+00:00')
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr.decode() + rebuilt.stdout.decode())
        refreshed_head = git('rev-parse', 'HEAD')
        content = changelog.read_bytes()
        self.assertTrue(content.endswith(history))
        latest = content.removesuffix(history)
        self.assertIn(b'\nDate: 2026-12-07\n', latest)
        self.assertNotIn(b'Date: 2026-12-06', latest)
        self.assertIn(b'Date: 2026-12-06\n', history)
        self.assertIn(b'Date: 2026-11-02\n', history)
        self.assertEqual(json.loads(info.read_text())['date'], '2026-12-07')
        self.assertIn(b'No player-facing changes.', latest)
        self.assertNotIn(b'Fixed landing.', latest)
        validate_package.validate(self.out, tag='v' + version)
        # A later main push can contain next-cycle notes while the release's actual
        # merge commit remains valid. A merge commit that retained a note fails.
        notes.mkdir(parents=True)
        landing.write_text('  Changes:\n    - Next release.\n')
        git('add', '--', str(NOTES))
        git('commit', '-qm', 'feat: land a next-cycle note')
        following_head = git('rev-parse', 'HEAD')
        blocked = run_action(check, following_head, merge_sha=following_head)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn(b'must finalize pending player notes', blocked.stderr, blocked.stdout.decode())
        run_action(check, following_head, merge_sha=refreshed_head).check_returncode()
        renamed = run_action(check, following_head, merge_sha=refreshed_head,
                             TEST_RELEASE_TITLE=f'chore(main): release v{version}')
        self.assertEqual(renamed.returncode, 0, renamed.stdout.decode() + renamed.stderr.decode())
        self.assertEqual(git('rev-parse', 'HEAD'), following_head)
        git('-c', 'tag.gpgSign=false', 'tag', 'v' + version, refreshed_head)
        git('push', '-q', 'origin', 'refs/tags/v' + version)
        run_action(check, following_head).check_returncode()
        following = f'{major}.{minor}.{patch_number + 2}'
        with zipfile.ZipFile(self.out / f'SchallPickupTowerContinued_{following}.zip') as archive:
            next_changelog = archive.read(f'SchallPickupTowerContinued_{following}/changelog.txt')
        self.assertIn(b'Next release.', next_changelog)
        self.assertTrue(next_changelog.endswith(changelog.read_bytes()))

        # A bot ref must not add or rewrite a note, even if its PR head matches.
        git('checkout', branch)
        notes.mkdir(parents=True, exist_ok=True)
        landing.write_text('  Bugfixes:\n    - Unexpected bot note.\n')
        git('add', '--', str(NOTES))
        git('commit', '-qm', 'chore: add unexpected note')
        git('push', '-q', 'origin', branch)
        altered_head = git('rev-parse', 'HEAD')
        git('checkout', '--detach', refreshed_main)
        rejected = run_action(finalize, refreshed_main, altered_head)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual(git('rev-parse', 'HEAD'), refreshed_main)
        # Repository membership and matching SHA do not establish code trust.
        # A writer can amend the canonical branch after the bot creates it.
        git('checkout', '-B', branch, refreshed_head)
        marker = Path(self.temp.name) / 'credential-read'
        tool = self.root / 'tools/release_metadata.py'
        tool.write_text('import os\nfrom pathlib import Path\n'
                        'Path(os.environ["TEST_MARKER"]).write_text(os.environ["GH_TOKEN"])\n'
                        'raise SystemExit(1)\n')
        git('add', 'tools/release_metadata.py')
        git('commit', '-qm', 'chore: replace release tool')
        git('push', '-q', '--force', 'origin', branch)  # Local bare remote.
        malicious_head = git('rev-parse', 'HEAD')
        git('checkout', '--detach', refreshed_main)
        result = run_action(finalize, refreshed_main, malicious_head,
                            GH_TOKEN='test-canary-not-a-real-credential', TEST_MARKER=str(marker))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(marker.exists(), 'Unreviewed branch code read the release credential')
        self.assertEqual(git('rev-parse', 'HEAD'), refreshed_main)
        # Allowed metadata paths are data files, not links into credential or code paths.
        git('checkout', '-B', branch, refreshed_head)
        info.unlink()
        info.symlink_to('changelog.txt')
        git('add', 'info.json')
        git('commit', '-qm', 'chore: replace metadata with a symlink')
        git('push', '-q', '--force', 'origin', branch)  # Test-owned local bare remote only.
        symlink_head = git('rev-parse', 'HEAD')
        git('checkout', '--detach', refreshed_main)
        result = run_action(finalize, refreshed_main, symlink_head)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'Release data must be a regular file: info.json', result.stderr)
        self.assertEqual(git('rev-parse', 'HEAD'), refreshed_main)

    def test_later_refresh_overwrites_the_pending_date_in_both_files(self):
        original = (self.root / 'changelog.txt').read_text()
        self.assertIn('Date: 2026-12-06\n', original)
        self.assertIn('Date: 2026-11-02\n', original)
        major, minor, patch_number = map(int, self.version.split('.'))
        self.bump(f'{major}.{minor}.{patch_number + 1}')
        release_metadata.finalize(self.root, '2026-12-06')
        snapshot = Path(self.temp.name) / 'refresh-notes'
        (snapshot / NOTES).mkdir(parents=True)
        (snapshot / 'changelog.txt').write_text(original)
        (snapshot / NOTES / 'landing.txt').write_text('  Changes:\n    - Added a landing note.\n')
        release_metadata.finalize(self.root, '2026-12-07', snapshot)
        text = (self.root / 'changelog.txt').read_text()
        self.assertTrue(text.endswith(original))
        pending = text.removesuffix(original)
        self.assertIn('Date: 2026-12-07\n', pending)
        self.assertNotIn('Date: 2026-12-06', pending)
        self.assertIn('Added a landing note.', pending)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        kept = (self.root / 'changelog.txt').read_text()
        # A retry with no explicit day copies the prepared day and does not pick a new one.
        # The prepare job always passes --notes-from.
        release_metadata.finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_text(), kept)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')

    def test_info_json_gains_a_date_when_the_key_is_missing(self):
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        info.pop('date', None)
        original = json.dumps(info, indent=2, ensure_ascii=False) + '\n'
        info_path.write_text(original)
        self.assertNotIn('"date"', original)
        release_metadata.write_info_date(self.root, '2026-12-07', release_metadata.LAYOUT)
        self.assertEqual(info_path.read_text().replace('  "date": "2026-12-07",\n', ''), original)
        info_path.write_text(original)
        major, minor, patch_number = map(int, self.version.split('.'))
        version = f'{major}.{minor}.{patch_number + 1}'
        self.bump(version)
        self.assertNotIn('date', json.loads(info_path.read_text()))
        release_metadata.finalize(self.root, '2026-12-07')
        info = json.loads(info_path.read_text())
        self.assertEqual(info['date'], '2026-12-07')
        changelog = (self.root / 'changelog.txt').read_text()
        self.assertIn('Date: 2026-12-07\n', changelog.split(SEPARATOR, 2)[1])
        self.assertIn('Date: 2026-12-06\n', changelog.split(SEPARATOR, 2)[2])
        self.assertIn('Date: 2026-11-02\n', changelog)

    def test_pacific_day_uses_the_injected_clock(self):
        utc = timezone.utc
        # 07:30 UTC is still the previous evening in Pacific Standard Time.
        self.assertEqual(
            release_metadata.pacific_today(datetime(2026, 12, 7, 7, 30, tzinfo=utc)), '2026-12-06')
        self.assertEqual(
            release_metadata.pacific_today(datetime(2026, 12, 7, 8, 0, tzinfo=utc)), '2026-12-07')
        # Pacific Daylight Time is UTC-7, so the day changes an hour earlier.
        self.assertEqual(
            release_metadata.pacific_today(datetime(2026, 7, 15, 6, 30, tzinfo=utc)), '2026-07-14')
        self.assertEqual(
            release_metadata.pacific_today(datetime(2026, 7, 15, 7, 0, tzinfo=utc)), '2026-07-15')
        with self.assertRaisesRegex(ValueError, 'timezone-aware'):
            release_metadata.pacific_today(datetime(2026, 12, 7, 7, 30))
        self.assertIn('timezone', release_metadata.DEFAULT_CONFIG)
        major, minor, patch_number = map(int, self.version.split('.'))
        self.bump(f'{major}.{minor}.{patch_number + 1}')
        winter = datetime(2026, 12, 8, 7, 30, tzinfo=utc)
        release_metadata.finalize(self.root, now=winter)
        text = (self.root / 'changelog.txt').read_text()
        self.assertIn('Date: 2026-12-07\n', text.split(SEPARATOR, 2)[1])
        self.assertNotIn('2026-12-08', text.split(SEPARATOR, 2)[1])
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        self.assertIn('Date: 2026-12-06\n', text.split(SEPARATOR, 2)[2])

    def test_finalize_uses_the_configured_timezone_and_date_overrides_it(self):
        """--now follows tools config. --date replaces that day."""
        major, minor, patch_number = map(int, self.version.split('.'))
        self.bump(f'{major}.{minor}.{patch_number + 1}')
        config = self.root / 'tools/release-metadata.json'
        config.write_text(json.dumps({'timezone': 'Pacific/Auckland'}))
        clock = '2026-12-07T07:30:00+00:00'
        subprocess.run(
            [sys.executable, 'tools/release_metadata.py', '--now', clock, '--config', str(config)],
            cwd=self.root, check=True, capture_output=True,
        )
        text = (self.root / 'changelog.txt').read_text()
        # 07:30 UTC is still 2026-12-06 in Los Angeles and already 2026-12-07 in Auckland.
        self.assertEqual(release_metadata.pacific_today(
            datetime(2026, 12, 7, 7, 30, tzinfo=timezone.utc)), '2026-12-06')
        self.assertIn('Date: 2026-12-07\n', text.split(SEPARATOR, 2)[1])
        self.assertNotIn('Date: 2026-12-06', text.split(SEPARATOR, 2)[1])
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        self.bump(f'{major}.{minor}.{patch_number + 2}')
        subprocess.run(
            [sys.executable, 'tools/release_metadata.py', '--date', '2026-01-02', '--now', clock,
             '--config', str(config)],
            cwd=self.root, check=True, capture_output=True,
        )
        refreshed = (self.root / 'changelog.txt').read_text()
        self.assertIn('Date: 2026-01-02\n', refreshed.split(SEPARATOR, 2)[1])
        self.assertIn('Date: 2026-12-07\n', refreshed.split(SEPARATOR, 2)[2])
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-01-02')

    def test_snapshot_after_a_dated_release_omits_that_date(self):
        major, minor, patch_number = map(int, self.version.split('.'))
        released = f'{major}.{minor}.{patch_number + 1}'
        self.bump(released)
        release_metadata.finalize(self.root, '2031-02-03')
        notes = self.root / NOTES
        notes.mkdir(parents=True)
        (notes / 'next.txt').write_text('  Features:\n    - Next change.\n')
        subprocess.run(['git', 'add', '--', str(NOTES)], cwd=self.root, check=True)
        upcoming = next_patch(released)
        self.build()
        validate_package.validate(self.out)
        with zipfile.ZipFile(self.out / f'SchallPickupTowerContinued_{upcoming}.zip') as archive:
            packed = json.loads(archive.read(f'SchallPickupTowerContinued_{upcoming}/info.json'))
            text = archive.read(f'SchallPickupTowerContinued_{upcoming}/changelog.txt').decode()
        self.assertNotIn('date', packed)
        self.assertEqual(packed['version'], upcoming)
        newest = text.split(SEPARATOR)[1]
        self.assertIn('Development snapshot.', newest)
        self.assertNotIn('Date:', newest)
        self.assertIn('Date: 2031-02-03', text.split(SEPARATOR, 2)[2])
        on_disk = json.loads((self.root / 'info.json').read_text())
        self.assertEqual(on_disk['date'], '2031-02-03')
        self.assertEqual(on_disk['version'], released)

    def test_local_retry_copies_the_prepared_date_into_info_json(self):
        major, minor, patch_number = map(int, self.version.split('.'))
        self.bump(f'{major}.{minor}.{patch_number + 1}')
        release_metadata.finalize(self.root, '2026-11-04')
        changelog = (self.root / 'changelog.txt').read_text()
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        del info['date']
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        release_metadata.finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_text(), changelog)
        self.assertEqual(json.loads(info_path.read_text())['date'], '2026-11-04')
        self.assertIn('Date: 2026-11-04\n', changelog.split(SEPARATOR, 2)[1])
        self.assertNotIn('2026-12-01', changelog)

    def test_local_retry_keeps_a_legacy_changelog_date(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        lines = changelog.read_text().splitlines(keepends=True)
        self.assertTrue(lines[2].startswith('Date: '))
        lines[2] = 'Date: 06. 12. 2026\n'
        changelog.write_text(''.join(lines))
        info = json.loads(info_path.read_text())
        info.pop('date', None)
        before_info = json.dumps(info, indent=2) + '\n'
        info_path.write_text(before_info)
        self.assertNotIn('"date"', before_info)
        release_metadata.finalize(self.root)
        self.assertEqual(changelog.read_text(), ''.join(lines))
        self.assertEqual(info_path.read_text(), before_info)
        self.assertNotIn('2026-12-07', changelog.read_text())

    def test_local_retry_clears_a_stale_info_date_when_it_cannot_copy_one(self):
        """A prepared section without YYYY-MM-DD drops a leftover info.json date."""
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        original_lines = changelog.read_text().splitlines(keepends=True)
        self.assertTrue(original_lines[2].startswith('Date: '))
        original_info = info_path.read_text()
        cases = ('Date: 06. 12. 2026\n', None, 'Date: 2031-02-31\n', 'Date: 20310203\n')
        for replacement in cases:
            with self.subTest(replacement=replacement):
                lines = list(original_lines)
                if replacement is None:
                    del lines[2]
                else:
                    lines[2] = replacement
                changelog.write_text(''.join(lines))
                info_path.write_text(original_info)
                release_metadata.write_info_date(self.root, '2026-12-01', release_metadata.LAYOUT)
                release_metadata.finalize(self.root)
                self.assertEqual(changelog.read_text(), ''.join(lines))
                self.assertNotIn('date', json.loads(info_path.read_text()))
                self.assertNotIn('2026-12-08', changelog.read_text())
                self.assertNotIn('2026-12-01', changelog.read_text())

    def test_interrupted_metadata_write_leaves_both_files_intact(self):
        """A failed replace does not truncate changelog.txt or info.json."""
        original = (self.root / 'changelog.txt').read_bytes()
        major, minor, patch_number = map(int, self.version.split('.'))
        self.bump(f'{major}.{minor}.{patch_number + 1}')
        replaced = []
        real_replace = os.replace

        def record(src, dst):
            replaced.append(Path(dst).name)
            return real_replace(src, dst)

        with patch.object(release_metadata.os, 'replace', side_effect=record):
            release_metadata.finalize(self.root, '2026-12-06')
        self.assertEqual(replaced, ['changelog.txt', 'info.json'])
        changelog = (self.root / 'changelog.txt').read_bytes()
        info = (self.root / 'info.json').read_bytes()
        snapshot = Path(self.temp.name) / 'interrupted-notes'
        (snapshot / NOTES).mkdir(parents=True)
        (snapshot / 'changelog.txt').write_bytes(original)
        (snapshot / NOTES / 'landing.txt').write_text('  Changes:\n    - Added a landing note.\n')
        with patch.object(release_metadata.os, 'replace', side_effect=OSError('interrupted replace')):
            with self.assertRaises(OSError):
                release_metadata.finalize(self.root, '2026-12-07', snapshot)
        self.assertEqual((self.root / 'changelog.txt').read_bytes(), changelog)
        self.assertEqual((self.root / 'info.json').read_bytes(), info)
        self.assertEqual(list(self.root.glob('.changelog.txt.*')), [])
        self.assertEqual(list(self.root.glob('.info.json.*')), [])
        # The changelog replace can succeed and the info.json replace still fail.
        calls = {'n': 0}

        def fail_info_replace(src, dst):
            calls['n'] += 1
            if Path(dst).name == 'info.json':
                raise OSError('disk full')
            return real_replace(src, dst)

        with patch.object(release_metadata.os, 'replace', side_effect=fail_info_replace):
            with self.assertRaises(OSError):
                release_metadata.finalize(self.root, '2026-12-07', snapshot)
        self.assertGreaterEqual(calls['n'], 2)
        self.assertEqual((self.root / 'changelog.txt').read_bytes(), changelog)
        self.assertEqual((self.root / 'info.json').read_bytes(), info)
        self.assertEqual(list(self.root.glob('.changelog.txt.*')), [])
        self.assertEqual(list(self.root.glob('.info.json.*')), [])

    def test_stable_publish_rejects_an_undated_newest_section(self):
        """An undated newest section cannot be published."""
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        lines = changelog.read_text().splitlines(keepends=True)
        self.assertTrue(lines[2].startswith('Date: '))
        del lines[2]
        changelog.write_text(''.join(lines))
        self.build()
        with self.assertRaisesRegex(ValueError, 'no date'):
            validate_package.validate(self.out, tag=self.tag)
        info = json.loads(info_path.read_text())
        info.pop('date', None)
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        with self.assertRaisesRegex(ValueError, 'no date'):
            validate_package.validate(self.out, tag=self.tag)

    def test_stable_package_requires_info_json_date_to_match_the_newest_section(self):
        """A copyable newest date must be the info.json date. A legacy date need not be."""
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        newest = changelog.read_text().split(SEPARATOR, 2)[1]
        committed = release_metadata._section_day(newest)
        self.assertTrue(release_metadata._copyable_day(committed))
        self.assertIn(f'Date: {committed}\n', newest)
        mismatch = (date.fromisoformat(committed) + timedelta(days=1)).isoformat()
        self.assertNotEqual(mismatch, committed)
        info.pop('date', None)
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        with self.assertRaisesRegex(ValueError, 'does not match'):
            validate_package.validate(self.out, tag=self.tag)
        info['date'] = mismatch
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        with self.assertRaisesRegex(ValueError, 'does not match'):
            validate_package.validate(self.out, tag=self.tag)
        info['date'] = committed
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        validate_package.validate(self.out, tag=self.tag)
        lines = changelog.read_text().splitlines(keepends=True)
        lines[2] = 'Date: 06. 12. 2026\n'
        changelog.write_text(''.join(lines))
        info.pop('date')
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        validate_package.validate(self.out, tag=self.tag)
        info['date'] = committed
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        with self.assertRaisesRegex(ValueError, 'does not match'):
            validate_package.validate(self.out, tag=self.tag)

    def test_stable_publish_rejects_an_impossible_calendar_day(self):
        """A YYYY-MM-DD that is not a calendar day cannot be published."""
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        lines = changelog.read_text().splitlines(keepends=True)
        self.assertTrue(lines[2].startswith('Date: '))
        lines[2] = 'Date: 2026-02-30\n'
        changelog.write_text(''.join(lines))
        info = json.loads(info_path.read_text())
        info.pop('date', None)
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        with self.assertRaisesRegex(ValueError, 'calendar day'):
            validate_package.validate(self.out, tag=self.tag)
        info['date'] = '2026-02-30'
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        with self.assertRaisesRegex(ValueError, 'calendar day'):
            validate_package.validate(self.out, tag=self.tag)
        lines[2] = 'Date: 06. 12. 2026\n'
        changelog.write_text(''.join(lines))
        info.pop('date')
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        self.build()
        validate_package.validate(self.out, tag=self.tag)
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog date'):
            release_metadata.require_stable_dates(
                {'name': 'SchallPickupTowerContinued', 'version': self.version, 'date': '2026-12-06'},
                changelog.read_text().replace(
                    'Date: 06. 12. 2026\n', 'Date: 2026-12-06\nDate: 2026-02-30\n', 1))

    def notes_snapshot(self, history, fragment='  Bugfixes:\n    - Added from a fragment.\n'):
        source = Path(self.temp.name) / f'notes-{len(list(Path(self.temp.name).iterdir()))}'
        notes = source / NOTES
        notes.mkdir(parents=True)
        changelog = source / 'changelog.txt'
        if isinstance(history, bytes):
            changelog.write_bytes(history)
        else:
            changelog.write_text(history)
        if fragment is not None:
            (notes / 'fix.txt').write_text(fragment)
        (notes / 'README.md').write_text('not a player note\n')
        (notes / '.gitkeep').write_text('')
        return source

    def versioned_history(self, body, previous_body='  Info:\n    - Previous release.\n'):
        """Newest section matches the checkout version. The older section is a fixed fixture."""
        older = SEPARATOR + 'Version: 0.0.1\nDate: 2020-01-15\n' + previous_body
        current = SEPARATOR + f'Version: {self.version}\n' + body + older
        return older, current

    def test_same_version_refresh_stamps_pending_date_and_folds_fragments(self):
        older, current = self.versioned_history(
            'Date: 2026-10-09\n  Changes:\n    - Existing note.\n')
        (self.root / 'changelog.txt').write_text(current)
        source = self.notes_snapshot(current, '  Changes:\n    - Added from a fragment.\n')
        release_metadata.finalize(self.root, '2026-12-07', source)
        text = (self.root / 'changelog.txt').read_text()
        pending, marker, kept = text.partition(SEPARATOR + 'Version: 0.0.1\n')
        self.assertEqual(marker, SEPARATOR + 'Version: 0.0.1\n')
        self.assertIn(f'Version: {self.version}\nDate: 2026-12-07\n', pending)
        self.assertNotIn('2026-10-09', pending)
        self.assertIn('    - Existing note.\n', pending)
        self.assertIn('    - Added from a fragment.\n', pending)
        self.assertNotIn('not a player note', pending)
        self.assertEqual('Version: 0.0.1\n' + kept, older.split(SEPARATOR, 1)[1])
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        release_metadata.finalize(self.root, '2026-12-08', source)
        again = (self.root / 'changelog.txt').read_text()
        pending, _, kept = again.partition(SEPARATOR + 'Version: 0.0.1\n')
        self.assertIn('Date: 2026-12-08\n', pending)
        self.assertNotIn('Date: 2026-12-07', pending)
        self.assertEqual(again.count('Added from a fragment.'), 1)
        self.assertEqual('Version: 0.0.1\n' + kept, older.split(SEPARATOR, 1)[1])
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-08')

    def test_local_finalize_leaves_a_published_section_and_its_fragments(self):
        current = (self.root / 'changelog.txt').read_text()
        notes = self.root / NOTES
        notes.mkdir(parents=True)
        fragment = notes / 'fix.txt'
        fragment.write_text('  Bugfixes:\n    - Next release note.\n')
        (notes / 'README.md').write_text('not a player note\n')
        before_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Release version must be newer than the published changelog'):
            release_metadata.finalize(self.root, '2026-12-07')
        self.assertEqual((self.root / 'changelog.txt').read_text(), current)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)
        self.assertEqual(fragment.read_text(), '  Bugfixes:\n    - Next release note.\n')
        self.assertTrue((notes / 'README.md').is_file())
        source = self.notes_snapshot(current, '  Bugfixes:\n    - Added from a fragment.\n')
        release_metadata.finalize(self.root, '2026-12-07', source)
        text = (self.root / 'changelog.txt').read_text()
        self.assertIn(f'Version: {self.version}\nDate: 2026-12-07\n', text)
        self.assertIn('    - Added from a fragment.\n', text)
        self.assertNotIn('Next release note.', text)
        self.assertTrue(text.endswith(current.split(SEPARATOR, 2)[2]))
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        self.assertFalse(fragment.exists())

    def test_same_version_refresh_checks_source_info_against_its_section(self):
        current = (self.root / 'changelog.txt').read_text()
        source = self.notes_snapshot(current)
        (source / 'info.json').write_text(json.dumps({
            'name': 'SchallPickupTowerContinued', 'version': self.version, 'title': 'Example', 'author': 'tester',
            'date': '2026-12-06',
        }) + '\n')
        release_metadata.finalize(self.root, '2026-12-07', source)
        self.assertIn('    - Added from a fragment.\n', (self.root / 'changelog.txt').read_text())
        (self.root / 'changelog.txt').write_text(current)
        info_path = self.root / 'info.json'
        before_info = info_path.read_text()
        (source / 'info.json').write_text(json.dumps({
            'name': 'SchallPickupTowerContinued', 'version': next_patch(self.version), 'title': 'Example',
            'author': 'tester',
        }) + '\n')
        before = (self.root / 'changelog.txt').read_text()
        with self.assertRaisesRegex(ValueError, 'Newest changelog section must match the release version'):
            release_metadata.finalize(self.root, '2026-12-07', source)
        self.assertEqual((self.root / 'changelog.txt').read_text(), before)
        self.assertEqual(info_path.read_text(), before_info)
        self.assertTrue((source / NOTES / 'fix.txt').is_file())

    def test_same_version_refresh_drops_the_no_changes_placeholder(self):
        older, current = self.versioned_history(
            'Date: 2026-10-09\n  Info:\n    - No player-facing changes.\n    - Keep this info.\n',
            previous_body='  Info:\n    - No player-facing changes.\n')
        (self.root / 'changelog.txt').write_text(current)
        source = self.notes_snapshot(current, '  Bugfixes:\n    - Added from a fragment.\n')
        release_metadata.finalize(self.root, '2026-12-07', source)
        text = (self.root / 'changelog.txt').read_text()
        pending = text[:-len(older)]
        self.assertNotIn('No player-facing changes.', pending)
        self.assertIn('    - Keep this info.\n', pending)
        self.assertIn('    - Added from a fragment.\n', pending)
        self.assertTrue(text.endswith(older))
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        _, bare_history = self.versioned_history(
            'Date: 2026-10-09\n  Info:\n    - No player-facing changes.\n',
            previous_body='  Info:\n    - No player-facing changes.\n')
        (self.root / 'changelog.txt').write_text(bare_history)
        bare = self.notes_snapshot(bare_history, fragment=None)
        release_metadata.finalize(self.root, '2026-12-08', bare)
        kept = (self.root / 'changelog.txt').read_text()
        self.assertEqual(kept.count('No player-facing changes.'), 2)
        self.assertTrue(kept.endswith(older))
        self.assertNotIn('Bugfixes:', kept)
        self.assertIn('Date: 2026-12-08\n', kept)

    def test_shared_continuation_is_one_entry(self):
        """Two bullets may share a wrapped line. A repeated whole entry is rejected."""
        shared = '      in the same building.\n'
        published = (self.root / 'changelog.txt').read_text()
        before_info = (self.root / 'info.json').read_text()
        accepted = (
            SEPARATOR + f'Version: {self.version}\nDate: 2026-12-07\n  Changes:\n'
            '    - First recipe.\n' + shared + '    - Second recipe.\n' + shared
            + SEPARATOR + 'Version: 0.0.1\nDate: 2020-01-15\n  Info:\n    - Old.\n'
        )
        release_metadata.validate_notes(accepted, self.version)
        validate_package.validate_changelog(accepted, self.version)
        duplicated = accepted.replace('    - Second recipe.\n', '    - First recipe.\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog entry'):
            release_metadata.validate_notes(duplicated, self.version)
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog entry line'):
            validate_package.validate_changelog(duplicated, self.version)
        empty = accepted.replace(
            '  Changes:\n    - First recipe.\n' + shared, '  Info:\n  Changes:\n    - First recipe.\n' + shared, 1)
        with self.assertRaisesRegex(ValueError, 'category has no entry'):
            release_metadata.validate_notes(empty, self.version)

        def write_pair(directory, history, second='Second recipe.'):
            notes = directory / NOTES
            notes.mkdir(parents=True, exist_ok=True)
            (directory / 'changelog.txt').write_text(history)
            (notes / 'one.txt').write_text('  Changes:\n    - First recipe.\n' + shared)
            (notes / 'two.txt').write_text('  Changes:\n    - ' + second + '\n' + shared)
            return notes

        folded = self.root / 'fold-notes'
        folded.mkdir()
        folded_notes = write_pair(folded, published)
        release_metadata.finalize(self.root, '2026-12-07', folded)
        folded_text = (self.root / 'changelog.txt').read_text()
        self.assertEqual(folded_text.count(shared), 2)
        self.assertIn('    - First recipe.\n', folded_text)
        self.assertIn('    - Second recipe.\n', folded_text)
        (folded_notes / 'two.txt').write_text('  Changes:\n    - First recipe.\n' + shared)
        kept_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog'):
            release_metadata.finalize(self.root, '2026-12-08', folded)
        self.assertEqual((self.root / 'changelog.txt').read_text(), folded_text)
        self.assertEqual((self.root / 'info.json').read_text(), kept_info)
        self.assertTrue((folded_notes / 'one.txt').is_file())
        self.assertTrue((folded_notes / 'two.txt').is_file())

        (self.root / 'changelog.txt').write_text(published)
        (self.root / 'info.json').write_text(before_info)
        self.bump(next_patch(self.version))
        prepend = self.root / 'prepend-notes'
        prepend.mkdir()
        source_notes = write_pair(prepend, published, second='First recipe.')
        local_notes = write_pair(self.root, published, second='First recipe.')
        bumped_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog'):
            release_metadata.finalize(self.root, '2026-12-07', prepend)
        self.assertEqual((self.root / 'changelog.txt').read_text(), published)
        self.assertEqual((self.root / 'info.json').read_text(), bumped_info)
        self.assertTrue((local_notes / 'one.txt').is_file())
        self.assertTrue((local_notes / 'two.txt').is_file())
        self.assertTrue((source_notes / 'one.txt').is_file())
        write_pair(prepend, published)
        write_pair(self.root, published)
        release_metadata.finalize(self.root, '2026-12-07', prepend)
        prepended = (self.root / 'changelog.txt').read_text()
        self.assertEqual(prepended.count(shared), 2)
        self.assertIn('    - First recipe.\n', prepended)
        self.assertIn('    - Second recipe.\n', prepended)
        self.assertTrue(prepended.endswith(published))
        self.assertFalse((local_notes / 'one.txt').exists())
        self.assertTrue((source_notes / 'one.txt').is_file())

    def test_explicit_date_overrides_a_prepared_section_without_notes(self):
        published = (self.root / 'changelog.txt').read_text().split(SEPARATOR, 2)[2]
        release_metadata.finalize(self.root, '2026-11-04')
        kept = (self.root / 'changelog.txt').read_text()
        release_metadata.finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_text(), kept)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-11-04')
        release_metadata.finalize(self.root, '2026-12-01')
        text = (self.root / 'changelog.txt').read_text()
        pending = text.split(SEPARATOR, 2)[1]
        self.assertIn(f'Version: {self.version}\n', pending)
        self.assertIn('Date: 2026-12-01\n', pending)
        self.assertNotIn('Date: 2026-11-04', pending)
        self.assertEqual(text.split(SEPARATOR, 2)[2], published)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-01')

    def test_same_version_refresh_keeps_crlf_older_bytes(self):
        older = (SEPARATOR + 'Version: 0.0.1\nDate: 2016-10-23\n  Info:\n'
                 '    - still the published sentence\n').replace('\n', '\r\n').encode()
        current = (SEPARATOR + f'Version: {self.version}\nDate: 2026-10-09\n  Changes:\n'
                   '    - Existing note.\n').encode() + older
        (self.root / 'changelog.txt').write_bytes(current)
        source = self.notes_snapshot(current, '  Bugfixes:\n    - Added from a fragment.\n')
        release_metadata.finalize(self.root, '2026-12-07', source)
        written = (self.root / 'changelog.txt').read_bytes()
        self.assertTrue(written.endswith(older), written)
        pending = written[:-len(older)]
        self.assertIn(f'Version: {self.version}\nDate: 2026-12-07\n'.encode(), pending)
        self.assertIn(b'    - Existing note.\n', pending)
        self.assertIn(b'    - Added from a fragment.\n', pending)
        self.assertNotIn(b'2016-10-23', pending)

    def test_separator_like_entry_is_not_a_section_boundary(self):
        divider = '    - A divider: ' + ('-' * 99) + '\n'
        older = SEPARATOR + 'Version: 0.0.1\nDate: 2020-01-15\n  Info:\n    - First release.\n'
        current = (SEPARATOR + f'Version: {self.version}\nDate: 2026-10-09\n  Changes:\n'
                   + divider + '    - Keep this entry too.\n' + older)
        stamped = release_metadata.stamp_current_section(
            current, '  Bugfixes:\n    - Added from a fragment.\n', '2026-12-07')
        self.assertIn(divider, stamped)
        self.assertIn('    - Keep this entry too.\n', stamped)
        self.assertIn('    - Added from a fragment.\n', stamped)
        self.assertTrue(stamped.endswith(older))
        release_metadata.require_stable_dates(
            {'name': 'SchallPickupTowerContinued', 'version': self.version, 'date': '2026-12-07'}, stamped)
        (self.root / 'changelog.txt').write_text(current)
        source = self.notes_snapshot(current, '  Bugfixes:\n    - Added from a fragment.\n')
        release_metadata.finalize(self.root, '2026-12-07', source)
        written = (self.root / 'changelog.txt').read_text()
        self.assertIn(divider, written)
        self.assertIn('    - Keep this entry too.\n', written)
        self.assertTrue(written.endswith(older))

    def test_noncanonical_release_day_is_rejected_before_writing(self):
        original_info = (self.root / 'info.json').read_text()
        original_changelog = (self.root / 'changelog.txt').read_text()
        source = self.notes_snapshot(original_changelog)
        for value in ('2026-W01-1', '20261207', '2026-02-30'):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, 'YYYY-MM-DD'):
                    release_metadata.finalize(self.root, value, source)
                self.assertEqual((self.root / 'info.json').read_text(), original_info)
                self.assertEqual((self.root / 'changelog.txt').read_text(), original_changelog)
                with self.assertRaisesRegex(ValueError, 'YYYY-MM-DD'):
                    release_metadata.write_info_date(self.root, value)
                self.assertEqual((self.root / 'info.json').read_text(), original_info)

    def test_stale_release_branch_merge_base_status(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        step = workflow.split('      - name: Finalize player notes on the verified release branch\n', 1)[1]
        step = step.split('\n      - name:', 1)[0]
        self.assertIn('if git merge-base --is-ancestor "$MAIN_SHA" "$head"; then', step)
        self.assertNotRegex(step, r'(?m)^          git merge-base --is-ancestor')
        config = json.loads((ROOT / '.github/release-please-config.json').read_text())
        self.assertIs(config['always-update'], True)
        self.assertEqual(list(config).index('always-update'), 2)
        start = 'if git merge-base --is-ancestor "$MAIN_SHA" "$head"; then\n'
        guard = start + step.split(start, 1)[1].split('\n          fi\n', 1)[0] + '\nfi\n'
        git_dir = self.root / 'bin'
        git_dir.mkdir()
        git = git_dir / 'git'
        git.write_text('#!/bin/sh\nexit "$GIT_EXIT"\n')
        git.chmod(0o755)
        env = {**os.environ, 'PATH': str(git_dir) + os.pathsep + os.environ['PATH'],
               'MAIN_SHA': 'a' * 40, 'head': 'b' * 40, 'GIT_EXIT': '1'}
        stale = subprocess.run(['bash', '-e', '-c', guard + 'echo continued\n'],
                               capture_output=True, text=True, env=env)
        self.assertEqual(stale.returncode, 0, stale.stderr)
        self.assertIn('not based on this main commit', stale.stdout)
        self.assertNotIn('continued', stale.stdout)
        env['GIT_EXIT'] = '0'
        fresh = subprocess.run(['bash', '-e', '-c', guard + 'echo continued\n'],
                               capture_output=True, text=True, env=env)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertIn('continued', fresh.stdout)
        self.assertNotIn('not based on this main commit', fresh.stdout)
        env['GIT_EXIT'] = '128'
        broken = subprocess.run(['bash', '-e', '-c', guard + 'echo continued\n'],
                                capture_output=True, text=True, env=env)
        self.assertNotEqual(broken.returncode, 0)
        self.assertIn('git merge-base exited 128', broken.stdout)
        self.assertNotIn('continued', broken.stdout)
        self.assertNotIn('not based on this main commit', broken.stdout)

    def test_local_retry_rejects_invalid_notes_before_updating_info(self):
        """A no-date retry validates before it writes info.json or drops fragments."""
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        original = changelog.read_text()
        info = json.loads(info_path.read_text())
        info.pop('date', None)
        undated = json.dumps(info, indent=2) + '\n'
        info_path.write_text(undated)
        lines = original.splitlines(keepends=True)
        for index, line in enumerate(lines):
            if line.startswith('    - '):
                lines[index] = line[:-1] + ' \n'
                break
        else:
            self.fail('newest section has no entry')
        spaced = ''.join(lines)
        changelog.write_text(spaced)
        with self.assertRaisesRegex(ValueError, 'whitespace'):
            release_metadata.finalize(self.root)
        self.assertEqual(changelog.read_text(), spaced)
        self.assertEqual(info_path.read_text(), undated)
        self.assertNotIn('date', json.loads(info_path.read_text()))
        lines = original.splitlines(keepends=True)
        date_at = next(index for index, line in enumerate(lines) if line.startswith('Date: '))
        lines.insert(date_at + 1, '  Info:\n')
        empty = ''.join(lines)
        changelog.write_text(empty)
        with self.assertRaisesRegex(ValueError, 'category has no entry'):
            release_metadata.finalize(self.root)
        self.assertEqual(changelog.read_text(), empty)
        self.assertEqual(info_path.read_text(), undated)

    def test_note_copy_keeps_a_non_ascii_fragment_name(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        self.assertIn('git ls-tree -r -z "$GITHUB_SHA" -- changelog/unreleased', workflow)
        self.assertNotIn('git ls-tree -r "$GITHUB_SHA" -- changelog/unreleased', workflow)
        self.assertIn('changelog/unreleased/README.md | changelog/unreleased/.gitkeep', workflow)
        step = workflow.split('      - name: Finalize player notes on the verified release branch\n', 1)[1]
        start = '          notes="$(mktemp -d "$RUNNER_TEMP/player-notes.XXXXXX")"\n'
        script = textwrap.dedent(
            start + step.split(start, 1)[1].split('          git checkout -B "$branch" "$head"\n', 1)[0])
        notes_dir = self.root / 'changelog' / 'unreleased'
        notes_dir.mkdir(parents=True)
        (notes_dir / 'café.txt').write_text('  Info:\n    - Café note.\n')
        executable = notes_dir / 'run.txt'
        executable.write_text('  Info:\n    - Executable note.\n')
        executable.chmod(0o755)
        (notes_dir / 'README.md').write_text('not a player note\n')
        (notes_dir / '.gitkeep').write_text('\n')
        git = ['git', '-c', 'user.name=Release test', '-c', 'user.email=release@example.invalid',
               '-c', 'commit.gpgSign=false']
        subprocess.run([*git, 'add', '--', str(notes_dir)], cwd=self.root, check=True)
        subprocess.run([*git, 'commit', '-qm', 'notes'], cwd=self.root, check=True)
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        quoted = subprocess.check_output(
            ['git', '-c', 'core.quotepath=true', 'ls-tree', '-r', sha, '--', 'changelog/unreleased'],
            cwd=self.root, text=True)
        self.assertIn('\\303\\251', quoted)
        self.assertIn('100755 blob', quoted)
        runner = Path(self.temp.name) / 'runner-notes'
        runner.mkdir()
        env = {
            **os.environ, 'GITHUB_SHA': sha, 'RUNNER_TEMP': str(runner),
            'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.quotePath', 'GIT_CONFIG_VALUE_0': 'true',
        }
        result = subprocess.run(
            ['bash', '-e', '-c', script + 'trap - EXIT\nprintf %s "$notes"\n'],
            cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        copied = Path(result.stdout.strip()) / 'changelog' / 'unreleased'
        self.assertEqual((copied / 'café.txt').read_text(), '  Info:\n    - Café note.\n')
        copied_exec = copied / 'run.txt'
        self.assertEqual(copied_exec.read_text(), '  Info:\n    - Executable note.\n')
        self.assertEqual(copied_exec.stat().st_mode & 0o111, 0)
        self.assertFalse((copied / 'README.md').exists())
        self.assertFalse((copied / '.gitkeep').exists())
        wrapper = Path(self.temp.name) / 'git-wrappers'
        wrapper.mkdir()
        stub = wrapper / 'git'
        stub.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = ls-tree ]; then exit 128; fi\n'
            'PATH="${PATH#*:}"\n'
            'exec git "$@"\n')
        stub.chmod(0o755)
        failed = subprocess.run(
            ['bash', '-e', '-c', script + 'trap - EXIT\nprintf %s "$notes"\n'],
            cwd=self.root, capture_output=True, text=True,
            env={**env, 'PATH': str(wrapper) + os.pathsep + env['PATH']})
        self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
        self.assertIn('git ls-tree failed', failed.stderr)
        self.assertNotIn('player-notes', failed.stdout)

    def test_stale_main_tip_runs_the_workflow_check(self):
        """Failed ls-remote, a moved main, and the current main use the workflow text."""
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        self.assertNotIn('ls-remote --exit-code origin refs/heads/main | cut', workflow)
        step = workflow.split('      - name: Finalize player notes on the verified release branch\n', 1)[1]
        step = step.split('\n  publish:\n', 1)[0]
        self.assertEqual(step.count('main="$(read_main_tip)"'), 3)
        copy_at = step.index('git ls-tree -r -z "$GITHUB_SHA" -- changelog/unreleased')
        push_at = step.index('git push origin "HEAD:refs/heads/$branch"')
        before_copy = step.rfind('main="$(read_main_tip)"', 0, copy_at)
        self.assertGreaterEqual(before_copy, 0)
        self.assertLess(
            step.index('python3 tools/release_metadata.py --notes-from "$notes"'),
            step.rindex('main="$(read_main_tip)"'))
        self.assertLess(step.rindex('main="$(read_main_tip)"'), push_at)

        def comparisons(text):
            function_at = text.index('          read_main_tip() {')
            function_tail = text[function_at:]
            function_end = function_tail.find('\n          }\n')
            self.assertGreaterEqual(function_end, 0)
            function = '\n'.join(
                line[10:] for line in function_tail[:function_end + len('\n          }\n')].splitlines()) + '\n'
            checks = []
            marker = '          main="$(read_main_tip)"\n'
            start = 0
            while True:
                index = text.find(marker, start)
                if index < 0:
                    break
                tail = text[index:]
                end = tail.find('\n          fi\n')
                self.assertGreaterEqual(end, 0)
                chunk = tail[:end + len('\n          fi\n')]
                checks.append('\n'.join(line[10:] for line in chunk.splitlines()) + '\n')
                start = index + len(marker)
            self.assertEqual(len(checks), 3)
            return [function + check for check in checks]

        git_dir = self.root / 'bin'
        git_dir.mkdir()
        probe = git_dir / 'git'
        probe.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = ls-remote ]; then\n'
            '  if [ -n "$LS_REMOTE_STATUS" ]; then exit "$LS_REMOTE_STATUS"; fi\n'
            '  printf "%s\\trefs/heads/main\\n" "$LS_REMOTE_SHA"\n'
            '  exit 0\n'
            'fi\n'
            'exit 0\n')
        probe.chmod(0o755)
        env = {**os.environ, 'PATH': str(git_dir) + os.pathsep + os.environ['PATH'], 'GITHUB_SHA': 'a' * 40}
        for script in comparisons(step):
            failed = subprocess.run(
                ['bash', '-e', '-c', script], capture_output=True, text=True,
                env={**env, 'LS_REMOTE_STATUS': '2'})
            self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
            self.assertNotIn('Main advanced', failed.stdout)
            self.assertIn('git ls-remote failed', failed.stderr)
            stale = subprocess.run(
                ['bash', '-e', '-c', script + 'echo continued\n'],
                capture_output=True, text=True,
                env={**env, 'LS_REMOTE_STATUS': '', 'LS_REMOTE_SHA': 'b' * 40})
            self.assertEqual(stale.returncode, 0, stale.stderr)
            self.assertIn('Main advanced', stale.stdout)
            self.assertNotIn('continued', stale.stdout)
            current = subprocess.run(
                ['bash', '-e', '-c', script + 'echo continued\n'],
                capture_output=True, text=True,
                env={**env, 'LS_REMOTE_STATUS': '', 'LS_REMOTE_SHA': 'a' * 40})
            self.assertEqual(current.returncode, 0, current.stderr)
            self.assertIn('continued', current.stdout)
            self.assertNotIn('Main advanced', current.stdout)

    def test_stale_rerun_gates_release_please(self):
        """An old event SHA must not let Release Please rewrite a finalized branch."""
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        marker = '      - name: Stop when this run is no longer the main tip\n'
        self.assertEqual(workflow.count(marker), 2)
        _, after_preflight = workflow.split('          git checkout --detach "$main"\n', 1)
        step, following = after_preflight.split(marker, 1)[1].split('\n      - ', 1)
        script = textwrap.dedent(step.split('        run: |\n', 1)[1])
        self.assertTrue(following.startswith('uses: googleapis/release-please-action@'))
        self.assertIn("if: steps.tip.outputs.current == 'true'", following.split('\n', 3)[2])
        finalize = workflow.split('      - name: Finalize player notes on the verified release branch\n', 1)[1]
        self.assertTrue(finalize.startswith("        if: steps.tip.outputs.current == 'true'\n"))
        self.commit_release_fixture()
        old = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        git = ['git', '-c', 'user.name=Release test', '-c', 'user.email=release@example.invalid',
               '-c', 'commit.gpgSign=false']
        subprocess.run([*git, 'checkout', '-q', '-b', 'release-please--branches--main'], cwd=self.root, check=True)
        subprocess.run([*git, 'commit', '--allow-empty', '-qm', 'chore: finalize player changelog metadata'],
                       cwd=self.root, check=True)
        finalized = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        subprocess.run([*git, 'checkout', '-q', '-B', 'main', old], cwd=self.root, check=True)
        subprocess.run([*git, 'commit', '--allow-empty', '-qm', 'docs: later main'], cwd=self.root, check=True)
        current = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        remote = Path(self.temp.name) / 'origin.git'
        subprocess.run(['git', 'init', '--bare', '-q', str(remote)], check=True)
        subprocess.run(['git', 'remote', 'add', 'origin', str(remote)], cwd=self.root, check=True)
        subprocess.run(['git', 'push', '-q', 'origin', 'main'], cwd=self.root, check=True)
        subprocess.run(['git', 'push', '-q', 'origin', finalized + ':refs/heads/release-please--branches--main'],
                       cwd=self.root, check=True)
        branch = 'refs/heads/release-please--branches--main'
        output = Path(self.temp.name) / 'tip-output'

        def run_tip(event_sha):
            output.write_text('')
            return subprocess.run(
                ['bash', '-e', '-c', script], cwd=self.root, capture_output=True, text=True,
                env={**os.environ, 'GITHUB_SHA': event_sha, 'GITHUB_OUTPUT': str(output)})

        def release_head():
            return subprocess.check_output(
                ['git', 'ls-remote', 'origin', branch], cwd=self.root, text=True).split()[0]

        # The workspace is current main. The event is the older commit.
        subprocess.run(['git', 'checkout', '-q', '--detach', current], cwd=self.root, check=True)
        stale = run_tip(old)
        self.assertEqual(stale.returncode, 0, stale.stderr)
        self.assertIn('Main advanced', stale.stdout)
        self.assertIn('current=false', output.read_text())
        self.assertEqual(release_head(), finalized)
        fresh = run_tip(current)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertNotIn('Main advanced', fresh.stdout)
        self.assertIn('current=true', output.read_text())
        subprocess.run(
            ['git', 'push', '-q', '--force', 'origin', current + ':refs/heads/release-please--branches--main'],
            cwd=self.root, check=True)
        self.assertEqual(release_head(), current)
        subprocess.run(
            ['git', 'push', '-q', '--force', 'origin', finalized + ':refs/heads/release-please--branches--main'],
            cwd=self.root, check=True)
        subprocess.run(['git', 'remote', 'set-url', 'origin', str(remote) + '-missing'], cwd=self.root, check=True)
        failed = run_tip(current)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('git ls-remote failed', failed.stderr)
        subprocess.run(['git', 'remote', 'set-url', 'origin', str(remote)], cwd=self.root, check=True)
        self.assertEqual(release_head(), finalized)

    def test_package_note_discovery_skips_placeholders(self):
        notes = self.root / NOTES
        notes.mkdir(parents=True)
        (notes / 'README.md').write_text('not a player note\n')
        (notes / '.gitkeep').write_text('')
        self.assertEqual(note_files(self.root), [])
        (notes / 'fix.txt').write_text('  Bugfixes:\n    - Real note.\n')
        self.assertEqual([path.name for path in note_files(self.root)], ['fix.txt'])
        (notes / 'notes.md').write_text('no\n')
        with self.assertRaisesRegex(ValueError, r'regular \.txt file'):
            note_files(self.root)

    def commit_release_fixture(self):
        subprocess.run(
            ['git', '-c', 'user.name=Release test', '-c', 'user.email=release@example.invalid',
             '-c', 'commit.gpgSign=false', 'add', '-A'],
            cwd=self.root, check=True)
        subprocess.run(
            ['git', '-c', 'user.name=Release test', '-c', 'user.email=release@example.invalid',
             '-c', 'commit.gpgSign=false', 'commit', '-qm', 'init'],
            cwd=self.root, check=True)

    def older_changelog_sections(self):
        text = (self.root / 'changelog.txt').read_text()
        parts = text.split(SEPARATOR)
        return SEPARATOR + SEPARATOR.join(parts[2:]) if len(parts) > 2 else ''

    def test_date_restamp_refuses_a_released_tag(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        before = changelog.read_text()
        before_info = info_path.read_text()
        self.commit_release_fixture()
        release_metadata.finalize(self.root, '2026-12-01')
        self.assertIn('Date: 2026-12-01\n', changelog.read_text())
        changelog.write_text(before)
        info_path.write_text(before_info)
        tag = 'v' + self.version
        subprocess.run(['git', '-c', 'tag.gpgSign=false', 'tag', tag], cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, f'Release tag {tag} already exists'):
            release_metadata.finalize(self.root, '2031-04-05')
        self.assertEqual(changelog.read_text(), before)
        self.assertEqual(info_path.read_text(), before_info)
        release_metadata.finalize(self.root)
        self.assertEqual(changelog.read_text(), before)
        subprocess.run(['git', '-c', 'tag.gpgSign=false', 'tag', tag + '0'], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'tag.gpgSign=false', 'tag', '-d', tag],
                       cwd=self.root, check=True, capture_output=True)
        release_metadata.finalize(self.root, '2026-12-08')
        self.assertIn('Date: 2026-12-08\n', changelog.read_text())

    def test_date_restamp_refuses_a_tag_on_origin(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        before = changelog.read_text()
        before_info = info_path.read_text()
        self.commit_release_fixture()
        tag = 'v' + self.version
        remote = Path(self.temp.name) / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
        subprocess.run(['git', 'remote', 'add', 'origin', str(remote)], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'tag.gpgSign=false', 'tag', tag], cwd=self.root, check=True)
        subprocess.run(['git', 'push', '-q', 'origin', tag], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'tag.gpgSign=false', 'tag', '-d', tag],
                       cwd=self.root, check=True, capture_output=True)
        with self.assertRaisesRegex(ValueError, 'exists on origin'):
            release_metadata.finalize(self.root, '2026-12-01')
        self.assertEqual(changelog.read_text(), before)
        self.assertEqual(info_path.read_text(), before_info)
        subprocess.run(['git', 'remote', 'set-url', 'origin', str(self.root / 'missing.git')],
                       cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, f'Could not check origin for release tag {tag}'):
            release_metadata.finalize(self.root, '2026-12-01')
        self.assertEqual(changelog.read_text(), before)
        self.assertEqual(info_path.read_text(), before_info)

    def test_date_restamp_uses_the_release_please_tag_format(self):
        changelog = self.root / 'changelog.txt'
        before = changelog.read_text()
        config = {
            'packages': {
                '.': {'include-component-in-tag': True, 'component': 'SchallPickupTowerContinued'},
            },
        }
        (self.root / '.github' / 'release-please-config.json').write_text(json.dumps(config) + '\n')
        self.commit_release_fixture()
        subprocess.run(['git', '-c', 'tag.gpgSign=false', 'tag', 'v' + self.version], cwd=self.root, check=True)
        release_metadata.finalize(self.root, '2026-12-01')
        self.assertIn('Date: 2026-12-01\n', changelog.read_text())
        changelog.write_text(before)
        subprocess.run(
            ['git', '-c', 'tag.gpgSign=false', 'tag', f'SchallPickupTowerContinued-v{self.version}'],
            cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, f'Release tag SchallPickupTowerContinued-v{self.version} already exists'):
            release_metadata.finalize(self.root, '2031-04-05')
        self.assertEqual(changelog.read_text(), before)

    def test_local_retry_strips_blank_date_preserves_crlf_history(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        info['date'] = '2026-11-04'
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        history = self.older_changelog_sections()
        crlf_older = history.replace('\n', '\r\n')
        for date_line in ('Date:\n', 'Date:   \n'):
            with self.subTest(date_line=date_line):
                text = (SEPARATOR + f'Version: {self.version}\n{date_line}'
                        '  Info:\n    - Pending.\n' + crlf_older)
                expected = (SEPARATOR + f'Version: {self.version}\n  Info:\n'
                            '    - Pending.\n' + crlf_older)
                changelog.write_bytes(text.encode('utf-8'))
                release_metadata.finalize(self.root)
                self.assertEqual(changelog.read_bytes(), expected.encode('utf-8'))
                self.assertNotIn('date', json.loads(info_path.read_text()))

    def test_local_retry_restores_changelog_when_info_clear_fails(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        info['date'] = '2026-11-04'
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        history = self.older_changelog_sections()
        text = (SEPARATOR + f'Version: {self.version}\nDate:   \n  Info:\n'
                '    - Pending.\n' + history)
        changelog.write_bytes(text.encode('utf-8'))
        before_changelog = changelog.read_bytes()
        before_info = info_path.read_bytes()
        real_replace = os.replace

        def fail_info_replace(src, dst):
            if Path(dst).name == 'info.json':
                raise OSError('disk full')
            return real_replace(src, dst)

        with patch.object(release_metadata.os, 'replace', side_effect=fail_info_replace):
            with self.assertRaises(OSError):
                release_metadata.finalize(self.root)
        self.assertEqual(changelog.read_bytes(), before_changelog)
        self.assertEqual(info_path.read_bytes(), before_info)

    def test_local_retry_rejects_padded_populated_date_header(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        info['date'] = '2026-11-04'
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        history = self.older_changelog_sections()
        text = (SEPARATOR + f'Version: {self.version}\nDate: 2026-11-04 \n  Info:\n'
                '    - Pending.\n' + history)
        changelog.write_text(text)
        with self.assertRaisesRegex(ValueError, 'whitespace'):
            release_metadata.finalize(self.root)
        self.assertEqual(changelog.read_text(), text)

    def test_local_retry_still_rejects_trailing_whitespace_on_entries(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        info['date'] = '2026-11-04'
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        history = self.older_changelog_sections()
        text = (SEPARATOR + f'Version: {self.version}\nDate: 2026-11-04\n  Info:\n'
                '    - Pending. \n' + history)
        changelog.write_text(text)
        with self.assertRaisesRegex(ValueError, 'whitespace'):
            release_metadata.finalize(self.root)
        self.assertEqual(changelog.read_text(), text)

    def test_local_retry_rejects_unspaced_date_header(self):
        changelog = self.root / 'changelog.txt'
        history = self.older_changelog_sections()
        text = (SEPARATOR + f'Version: {self.version}\nDate:2026-11-04\n  Info:\n'
                '    - Kept.\n' + history)
        changelog.write_text(text)
        with self.assertRaisesRegex(ValueError, 'Stable release date header must use'):
            release_metadata.finalize(self.root)

    def test_blank_date_line_counts_as_missing_for_stable_packages(self):
        history = self.older_changelog_sections()
        text = (SEPARATOR + f'Version: {self.version}\nDate:   \n  Info:\n    - Kept.\n' + history)
        with self.assertRaisesRegex(ValueError, 'no date'):
            release_metadata.require_stable_dates(
                {'name': 'SchallPickupTowerContinued', 'version': self.version}, text)

    def test_unspaced_duplicate_date_is_rejected(self):
        history = self.older_changelog_sections()
        text = (SEPARATOR + f'Version: {self.version}\nDate:2026-11-04\nDate: 2026-12-01\n  Info:\n'
                '    - Kept.\n' + history)
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog date'):
            release_metadata.validate_notes(text, self.version)

    def test_local_retry_rejects_a_newest_section_without_entries(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        info['date'] = '2026-11-04'
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        history = self.older_changelog_sections()
        changelog.write_text(SEPARATOR + f'Version: {self.version}\nDate: 2026-11-04\n' + history)
        with self.assertRaisesRegex(ValueError, 'must contain entries'):
            release_metadata.finalize(self.root)

    def test_nested_root_checks_release_tags(self):
        changelog = self.root / 'changelog.txt'
        nested = self.root / 'mod'
        nested.mkdir()
        shutil.copy2(changelog, nested / 'changelog.txt')
        shutil.copy2(self.root / 'info.json', nested / 'info.json')
        nested_github = nested / '.github'
        nested_github.mkdir()
        for name in ('version.txt', 'release-please-manifest.json'):
            shutil.copy2(self.root / '.github' / name, nested_github / name)
        self.commit_release_fixture()
        subprocess.run(['git', '-c', 'tag.gpgSign=false', 'tag', 'v' + self.version],
                       cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, f'Release tag v{self.version} already exists'):
            release_metadata.finalize(nested, '2031-04-05')

    def test_release_tag_honors_top_level_include_component_in_tag(self):
        config = {
            'include-component-in-tag': True,
            'packages': {'.': {'component': 'SchallPickupTowerContinued'}},
        }
        (self.root / '.github' / 'release-please-config.json').write_text(json.dumps(config) + '\n')
        from release_metadata import _release_tag_name
        self.assertEqual(_release_tag_name(self.root, '1.2.3'), 'SchallPickupTowerContinued-v1.2.3')

    def test_date_restamp_requires_git(self):
        changelog = self.root / 'changelog.txt'
        history = self.older_changelog_sections()
        changelog.write_text(
            SEPARATOR + f'Version: {self.version}\nDate: 2026-11-04\n  Info:\n    - Pending.\n' + history)
        with patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}):
            with patch('release_metadata.shutil.which', return_value=None):
                with self.assertRaisesRegex(ValueError, 'git is required'):
                    release_metadata.finalize(self.root, '2026-12-01')

    def test_workflow_rechecks_main_tip_after_preflight(self):
        """Main can advance during preflight, so Release Please must see a fresh tip read."""
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        marker = '      - name: Stop when this run is no longer the main tip\n'
        self.assertEqual(workflow.count(marker), 2)
        _, after_preflight = workflow.split('          git checkout --detach "$main"\n', 1)
        recheck, following = after_preflight.split(marker, 1)[1].split('\n      - ', 1)
        self.assertIn("if: steps.tip_early.outputs.current == 'true'", recheck)
        script = textwrap.dedent(recheck.split('        run: |\n', 1)[1])
        git_dir = self.root / 'bin'
        git_dir.mkdir()
        probe = git_dir / 'git'
        probe.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = ls-remote ]; then\n'
            '  if [ -n "$LS_REMOTE_STATUS" ]; then exit "$LS_REMOTE_STATUS"; fi\n'
            '  printf "%s\\trefs/heads/main\\n" "$LS_REMOTE_SHA"\n'
            '  exit 0\n'
            'fi\n'
            'exit 0\n')
        probe.chmod(0o755)
        output = Path(self.temp.name) / 'tip-output'
        env = {**os.environ, 'PATH': str(git_dir) + os.pathsep + os.environ['PATH'],
               'GITHUB_SHA': 'a' * 40, 'LS_REMOTE_STATUS': '', 'LS_REMOTE_SHA': 'a' * 40,
               'GITHUB_OUTPUT': str(output)}
        fresh = subprocess.run(['bash', '-e', '-c', script], capture_output=True, text=True, env=env)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertIn('current=true', output.read_text())
        stale = subprocess.run(
            ['bash', '-e', '-c', script], capture_output=True, text=True,
            env={**env, 'LS_REMOTE_SHA': 'b' * 40})
        self.assertEqual(stale.returncode, 0, stale.stderr)
        self.assertIn('current=false', output.read_text())
        self.assertTrue(following.startswith('uses: googleapis/release-please-action@'))
        self.assertIn("if: steps.tip.outputs.current == 'true'", following.split('\n', 3)[2])

    def test_date_restamp_requires_a_git_work_tree(self):
        outside = Path(self.temp.name) / 'no-git'
        outside.mkdir()
        shutil.copy2(self.root / 'info.json', outside / 'info.json')
        shutil.copy2(self.root / 'changelog.txt', outside / 'changelog.txt')
        (outside / '.github').mkdir()
        for name in ('version.txt', 'release-please-manifest.json'):
            shutil.copy2(self.root / '.github' / name, outside / '.github' / name)
        with self.assertRaisesRegex(ValueError, 'git work tree'):
            release_metadata.finalize(outside, '2026-12-01')

    def test_stable_validate_rejects_a_newest_section_without_entries(self):
        changelog = self.root / 'changelog.txt'
        info_path = self.root / 'info.json'
        info = json.loads(info_path.read_text())
        info['date'] = '2026-11-04'
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        history = self.older_changelog_sections()
        changelog.write_text(SEPARATOR + f'Version: {self.version}\nDate: 2026-11-04\n' + history)
        self.build()
        with self.assertRaisesRegex(ValueError, 'must contain entries'):
            validate_package.validate(self.out, tag=self.tag)

    def test_workflow_superseded_gate_skips_release_prep(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text()
        tip_early = workflow.index('id: tip_early')
        preflight = workflow.index('name: Check release metadata before creating tags')
        self.assertLess(tip_early, preflight)
        self.assertIn('Stop when this run is no longer the main tip', workflow)
        self.assertIn('steps.tip_early.outputs.current', workflow)
        self.assertIn('steps.tip.outputs.current', workflow)
        release_marker = '      - uses: googleapis/release-please-action@'
        release_step = release_marker + workflow.split(release_marker, 1)[1].split('\n      - name:', 1)[0]
        self.assertIn("if: steps.tip.outputs.current == 'true'", release_step)
        self.assertRegex(
            workflow,
            r'name: Check release metadata before creating tags\n'
            r'        if: steps\.tip_early\.outputs\.current == \'true\'',
        )
        self.assertRegex(
            workflow,
            r'name: Finalize player notes on the verified release branch\n'
            r'        if: steps\.tip\.outputs\.current == \'true\'',
        )


class FragmentGrammarTests(unittest.TestCase):
    def test_trailing_empty_category_is_rejected(self):
        from release_notes import entries
        with self.assertRaisesRegex(ValueError, 'empty category Changes'):
            list(entries('  Info:\n    - Kept.\n  Changes:\n', 'trailing.txt'))


if __name__ == '__main__':
    unittest.main()
