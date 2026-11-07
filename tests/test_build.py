import tempfile
import unittest
from pathlib import Path

from pdtools import build

# What CMake wrote with a Russian Visual Studio: the letters of the prefix as '?'.
RULES = (b'rule C_COMPILER__PdtSelftest_Release\r\n  deps = msvc\r\n'
         b'msvc_deps_prefix = ??????????: ????????? ?????:  \r\n  command = cl.exe $in\r\n')
REAL = 'Примечание: включение файла: '.encode('utf-8')


class DepsPrefix(unittest.TestCase):
    def folder(self, tmp, rules=RULES):
        rules_path = Path(tmp) / 'CMakeFiles' / 'rules.ninja'
        rules_path.parent.mkdir()
        rules_path.write_bytes(rules)
        return Path(tmp)

    def test_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = self.folder(tmp)
            self.assertTrue(build.fix_deps_prefix(folder, REAL))
            self.assertEqual(build.deps_prefix_of(folder), REAL)
            # Only that line changed, its line end too stayed.
            rules = (folder / 'CMakeFiles' / 'rules.ninja').read_bytes()
            self.assertEqual(rules, RULES.replace(b'??????????: ????????? ?????:  ', REAL))
            self.assertFalse(build.fix_deps_prefix(folder, REAL))

    def test_nothing_to_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(build.fix_deps_prefix(Path(tmp), REAL))
            self.assertIsNone(build.deps_prefix_of(Path(tmp)))
            folder = self.folder(tmp)
            self.assertFalse(build.fix_deps_prefix(folder, None))


if __name__ == '__main__':
    unittest.main()
