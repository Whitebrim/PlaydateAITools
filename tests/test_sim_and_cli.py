import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from pdtools import cli, sim


class DataFiles(unittest.TestCase):
    def test_put_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, src = Path(tmp) / 'Data', Path(tmp) / 'src'
            data.mkdir()
            src.mkdir()
            (data / 'save.json').write_text('mine')
            (src / 'save.json').write_text('for the test')
            (src / 'extra.txt').write_text('new')
            placed = sim.put_files(data, [src / 'save.json', src / 'extra.txt'])
            self.assertEqual((data / 'save.json').read_text(), 'for the test')
            self.assertEqual((data / 'extra.txt').read_text(), 'new')
            (data / 'save.json').write_text('the game saved over it')
            sim.restore_files(placed)
            self.assertEqual((data / 'save.json').read_text(), 'mine')
            self.assertFalse((data / 'extra.txt').exists())
            backup = next(saved for _, saved in placed if saved is not None)
            self.assertFalse(backup.parent.exists())


class Failures(unittest.TestCase):
    def check(self, log, until, matched):
        with contextlib.redirect_stdout(io.StringIO()):
            cli._exit_on_failure(log, until, matched)

    def test_passes(self):
        self.check('pdt done\n', 'pdt done', True)
        self.check('pdt ready\n', None, False)  # no --until, no script: a plain run

    def test_fails(self):
        for log, matched in (('pdt failed boom\n', True), ('pdt ready\n', False)):
            with self.assertRaises(SystemExit):
                self.check(log, 'pdt done', matched)


class Arguments(unittest.TestCase):
    def test_all_and_quiet_exclude_each_other(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            cli.main(['sim', 'run', 'x.pdx', '--all', '--quiet'])
        self.assertEqual(e.exception.code, 2)

    def test_rm_checks_paths_before_the_device(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            cli.main(['device', 'rm', 'System/Launcher.pdx'])
        self.assertEqual(e.exception.code, 2)
        self.assertIn('changes only', err.getvalue())


if __name__ == '__main__':
    unittest.main()
