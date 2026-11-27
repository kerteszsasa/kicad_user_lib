import io
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from idata_release import run_release
from release_target import schematic_revision
from test_idata_release import (
    FakeRunner, make_project, available_interactive_html_bom_finder,
    available_fabrication_toolkit_finder, available_ssconvert_finder,
)


class VersionedReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.parent = Path(self.temporary.name)
        self.project = make_project(self.parent)
        self.schematic = self.project / 'Demo.kicad_sch'
        self.schematic.write_text(
            '(kicad_sch (title_block (title "Demo (test)") (rev "3v17")))'
        )
        self.target = self.parent / 'Demo_3v17'
        self.output = io.StringIO()
        self.runner = FakeRunner({'sch': {'sheets': []}, 'pcb': {'violations': []}})

    def release(self, answers='\n\n'):
        return run_release(
            self.project, input_stream=io.StringIO(answers), output_stream=self.output,
            runner=self.runner, board2pdf_finder=lambda: ['board2pdf-cli.py'],
            interactive_html_bom_finder=available_interactive_html_bom_finder,
            fabrication_toolkit_finder=available_fabrication_toolkit_finder,
            ssconvert_finder=available_ssconvert_finder,
        )

    def existing_release(self):
        self.target.mkdir()
        for name in ('DOC', 'PRODUCTION'):
            (self.target / name).mkdir()
            (self.target / name / 'old.txt').write_text('old')
        (self.target / 'Demo_3v17.zip').write_bytes(b'old archive')
        (self.target / 'notes.txt').write_text('keep')

    def test_default_uses_rev_and_only_publishes_artifacts(self):
        before = {p.name: p.read_bytes() for p in self.project.iterdir()}
        self.assertEqual(self.release(), 0, self.output.getvalue())
        self.assertTrue(self.target.is_dir())
        self.assertEqual(set(p.name for p in self.target.iterdir()),
                         {'DOC', 'PRODUCTION', 'Demo_3v17.zip'})
        with zipfile.ZipFile(self.target / 'Demo_3v17.zip') as archive:
            self.assertEqual(set(archive.namelist()), {
                'DOC/Demo_3v17.pdf', 'DOC/Demo_3v17_Assembly.pdf',
                'DOC/Demo_3v17.html', 'DOC/Demo_3v17_BOM.xls',
                'PRODUCTION/Demo_3v17_BOM.csv', 'PRODUCTION/Demo_3v17_Gerber.zip',
                'PRODUCTION/Demo_3v17_Positions.csv',
            })
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.project.iterdir()})
        self.assertIn('Demo_3v17', self.output.getvalue())
        for command in self.runner.commands[:2]:
            self.assertTrue(any(str(self.project) in str(part) for part in command))
        self.assertEqual(set(p.name for p in self.parent.iterdir()), {'Demo', 'Demo_3v17'})

    def test_missing_rev_allows_manual_version(self):
        self.schematic.write_text('(kicad_sch (title_block (title "rev fake")))')
        self.assertEqual(self.release('\nDemo_4v1\n'), 0, self.output.getvalue())
        self.assertTrue((self.parent / 'Demo_4v1' / 'Demo_4v1.zip').is_file())

    def test_mismatch_requires_explicit_confirmation(self):
        for confirmation in ('\n', 'n\n', '', 'unknown\n'):
            with self.subTest(confirmation=confirmation):
                self.assertEqual(self.release('\nDemo_3v18\n' + confirmation), 1)
                self.assertFalse((self.parent / 'Demo_3v18').exists())
                self.assertEqual(self.runner.commands, [])
        self.assertEqual(self.release('\nDemo_3v18\nyes\n'), 0)
        self.assertIn('3v17', self.schematic.read_text())

    def test_existing_destination_declined_or_eof_preserves_outputs(self):
        self.existing_release()
        for answer in ('\n', 'n\n', ''):
            self.assertEqual(self.release('\n\n' + answer), 1)
            self.assertEqual((self.target / 'DOC/old.txt').read_text(), 'old')
            self.assertEqual(self.runner.commands, [])

    def test_confirmed_overwrite_preserves_unrelated_files(self):
        self.existing_release()
        self.assertEqual(self.release('\n\ny\n'), 0, self.output.getvalue())
        self.assertFalse((self.target / 'DOC/old.txt').exists())
        self.assertEqual((self.target / 'notes.txt').read_text(), 'keep')

    def test_export_failure_preserves_previous_release(self):
        self.existing_release()
        self.runner.export_returncode = 2
        self.assertEqual(self.release('\n\ny\n'), 2)
        self.assertEqual((self.target / 'DOC/old.txt').read_text(), 'old')
        self.assertEqual((self.target / 'Demo_3v17.zip').read_bytes(), b'old archive')
        self.assertEqual(set(p.name for p in self.parent.iterdir()), {'Demo', 'Demo_3v17'})

    def test_failed_check_does_not_create_destination(self):
        self.runner.returncode = 2
        self.assertEqual(self.release(), 2)
        self.assertFalse(self.target.exists())

    def test_failed_install_restores_previous_release(self):
        self.existing_release()
        original_replace = Path.replace

        def fail_install(path, destination):
            if Path(destination) == self.target / 'PRODUCTION' and path.parent.name != 'backup':
                raise OSError('simulated installation failure')
            return original_replace(path, destination)

        with patch.object(Path, 'replace', fail_install):
            self.assertEqual(self.release('\n\ny\n'), 2)
        self.assertEqual((self.target / 'DOC/old.txt').read_text(), 'old')
        self.assertEqual((self.target / 'PRODUCTION/old.txt').read_text(), 'old')
        self.assertEqual((self.target / 'Demo_3v17.zip').read_bytes(), b'old archive')

    def test_invalid_names_are_reprompted_without_creating_paths(self):
        for name in ('Demo_', 'Other_3v17', 'Demo_../escape', 'Demo_foo\\bar', 'Demo_\x1bfoo'):
            with self.subTest(name=name):
                self.assertEqual(self.release('\n' + name + '\n'), 1)
                self.assertFalse(self.target.exists())
                self.assertEqual(self.runner.commands, [])

    def test_eof_and_interrupt_stop_without_changes(self):
        self.assertEqual(self.release(''), 1)
        self.assertEqual(self.release('\n'), 1)
        with patch('idata_release.find_project_files', side_effect=KeyboardInterrupt):
            self.assertEqual(self.release(), 1)
        self.assertFalse(self.target.exists())

    def test_symlink_destination_is_rejected(self):
        other = self.parent / 'other'
        other.mkdir()
        self.target.symlink_to(other, target_is_directory=True)
        self.assertEqual(self.release('\n\ny\n'), 2)
        self.assertEqual(list(other.iterdir()), [])

    def test_other_releases_and_source_artifacts_are_preserved(self):
        old = self.parent / 'Demo_3v16'
        old.mkdir()
        (old / 'Demo_3v16.zip').write_text('previous version')
        for name in ('DOC', 'PRODUCTION'):
            (self.project / name).mkdir()
            (self.project / name / 'existing.txt').write_text('source artifact')
        self.assertEqual(self.release(), 0)
        self.assertEqual((old / 'Demo_3v16.zip').read_text(), 'previous version')
        self.assertEqual((self.project / 'DOC/existing.txt').read_text(), 'source artifact')
        self.assertEqual((self.project / 'PRODUCTION/existing.txt').read_text(), 'source artifact')

    def test_final_conversion_failure_does_not_publish_partial_outputs(self):
        self.runner.ssconvert_returncode = 2
        self.assertEqual(self.release(), 2)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.parent.iterdir()), [self.project])

    def test_failed_first_install_removes_new_destination(self):
        original_replace = Path.replace

        def fail_install(path, destination):
            if Path(destination) == self.target / 'PRODUCTION':
                raise OSError('cannot publish')
            return original_replace(path, destination)

        with patch.object(Path, 'replace', fail_install):
            self.assertEqual(self.release(), 2)
        self.assertEqual(list(self.parent.iterdir()), [self.project])

    def test_rev_is_read_only_from_root_title_block(self):
        self.schematic.write_text('''(kicad_sch
            (lib_symbols (symbol "fake" (title_block (rev "wrong"))))
            (title_block (title "(rev \\\"fake\\\")") (rev "3v17")))''')
        self.assertEqual(schematic_revision(self.schematic), '3v17')

    def test_empty_rev_and_empty_name_reprompt(self):
        self.schematic.write_text('(kicad_sch (title_block (rev "")))')
        self.assertEqual(self.release('\n\nDemo_1v0\n'), 0)
        self.assertIn('Invalid release name', self.output.getvalue())

    def test_unknown_mode_reprompts(self):
        self.assertEqual(self.release('unknown\n\n\n'), 0)
        self.assertIn('Please choose 1 or 2', self.output.getvalue())

    def test_input_interrupt_stops_without_changes(self):
        with patch('release_target._read_answer', side_effect=KeyboardInterrupt):
            self.assertEqual(self.release(), 1)
        self.assertEqual(list(self.parent.iterdir()), [self.project])

    def test_backup_setup_failure_cleans_temporary_directories(self):
        original_mkdir = Path.mkdir

        def fail_backup(path, *args, **kwargs):
            if path.name == 'backup':
                raise OSError('cannot create backup directory')
            return original_mkdir(path, *args, **kwargs)

        with patch.object(Path, 'mkdir', fail_backup):
            self.assertEqual(self.release(), 2)
        self.assertEqual(list(self.parent.iterdir()), [self.project])

    def test_destination_creation_failure_cleans_backup(self):
        original_mkdir = Path.mkdir

        def fail_destination(path, *args, **kwargs):
            if path == self.target:
                raise OSError('cannot create destination')
            return original_mkdir(path, *args, **kwargs)

        with patch.object(Path, 'mkdir', fail_destination):
            self.assertEqual(self.release(), 2)
        self.assertEqual(list(self.parent.iterdir()), [self.project])

    def test_staging_cleanup_error_is_reported_without_traceback(self):
        original_cleanup = tempfile.TemporaryDirectory.cleanup
        retained = []

        def fail_cleanup(temporary):
            retained.append(temporary)
            raise OSError('cannot clean staging')

        try:
            with patch('idata_release.tempfile.TemporaryDirectory.cleanup', fail_cleanup):
                self.assertEqual(self.release(), 2)
            self.assertTrue(Path(retained[0].name).is_dir())
            self.assertIn(retained[0].name, self.output.getvalue())
        finally:
            for temporary in retained:
                original_cleanup(temporary)
        self.assertIn('Could not remove temporary release directory', self.output.getvalue())

    def test_failed_restoration_preserves_backup_and_reports_its_path(self):
        self.existing_release()
        original_replace = Path.replace

        def fail_install_and_restore(path, destination):
            if Path(destination) == self.target / 'PRODUCTION':
                raise OSError('cannot replace production')
            return original_replace(path, destination)

        with patch.object(Path, 'replace', fail_install_and_restore):
            self.assertEqual(self.release('\n\ny\n'), 2)
        backups = list(self.parent.glob('.idata_release_backup_*/backup'))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / 'DOC/old.txt').read_text(), 'old')
        self.assertEqual((backups[0] / 'PRODUCTION/old.txt').read_text(), 'old')
        self.assertIn(str(backups[0]), self.output.getvalue())
        self.assertEqual((self.target / 'Demo_3v17.zip').read_bytes(), b'old archive')


class TerminalInputTests(unittest.TestCase):
    def test_terminal_prefill_can_be_edited_at_end(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        child = subprocess.Popen(
            [sys.executable, '-c',
             'import sys; from release_target import _read_answer; '
             'print("RESULT=" + _read_answer("Release name: ", sys.stdin, sys.stdout, '
             'initial="Demo_3v17"), flush=True)'],
            cwd=Path(__file__).parent, stdin=slave, stdout=slave, stderr=slave,
        )
        os.close(slave)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        output = b''
        deadline = time.monotonic() + 5
        sent = False
        while time.monotonic() < deadline:
            readable, _, _ = select.select([master], [], [], 0.1)
            if readable:
                try:
                    output += os.read(master, 8192)
                except OSError:
                    break
            if not sent and b'Release name: Demo_3v17' in output:
                os.write(master, b'\x7f8\n')
                sent = True
            if b'RESULT=Demo_3v18' in output:
                break
        self.assertIn(b'RESULT=Demo_3v18', output)
        self.assertEqual(child.wait(timeout=5), 0)


if __name__ == '__main__':
    unittest.main()
