import os
import tempfile
import time
import unittest
from pathlib import Path

from pdtools import device, disk


class CopyChanged(unittest.TestCase):
    def test_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / 'Game.pdx', Path(tmp) / 'disk' / 'Game.pdx'
            (src / 'images').mkdir(parents=True)
            (src / 'pdex.bin').write_bytes(b'abc')
            (src / 'pdex.dll').write_bytes(b'the Simulator build')
            (src / 'images' / 'a.pdi').write_bytes(b'1234')
            self.assertEqual(disk.copy_changed(src, dst), (2, 0, 0))
            self.assertFalse((dst / 'pdex.dll').exists())
            self.assertEqual(disk.copy_changed(src, dst), (0, 2, 0))
            # The same size with another content, written later: copied. A file the .pdx has no more: deleted.
            (src / 'pdex.bin').write_bytes(b'xyz')
            later = time.time() + 100
            os.utime(src / 'pdex.bin', (later, later))
            (dst / 'old.pdi').write_bytes(b'gone')
            self.assertEqual(disk.copy_changed(src, dst), (1, 1, 1))
            self.assertEqual((dst / 'pdex.bin').read_bytes(), b'xyz')
            self.assertFalse((dst / 'old.pdi').exists())


class PartsOf(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(disk.parts_of('Data/com.x.y/save.json'), ['Data', 'com.x.y', 'save.json'])
        self.assertEqual(disk.parts_of(''), [])
        self.assertEqual(disk.parts_of('Data\\com.x.y\\'), ['Data', 'com.x.y'])

    def test_not_on_the_disk(self):
        for path in ('../x', 'Data/../System', '/Data/x', 'C:/x', 'Data/a:b'):
            with self.assertRaises(device.DeviceError, msg=path):
                disk.parts_of(path)

    def test_changeable(self):
        self.assertEqual(disk.parts_of('data/com.x.y/a', changeable=True), ['data', 'com.x.y', 'a'])
        self.assertEqual(disk.parts_of('Games/User/X.pdx', changeable=True), ['Games', 'User', 'X.pdx'])
        self.assertEqual(disk.parts_of('Screenshots/a.gif', changeable=True), ['Screenshots', 'a.gif'])
        for path in ('', 'Data', 'Data/', 'Games/User', 'Games/Purchased/X.pdx', 'System/Launcher.pdx', 'crashlog.txt'):
            with self.assertRaises(device.DeviceError, msg=path):
                disk.parts_of(path, changeable=True)


class ListAndRemove(unittest.TestCase):
    def test_listing_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'a').mkdir()
            (root / 'a' / 'one.txt').write_bytes(b'12345')
            (root / 'b.txt').write_bytes(b'')
            self.assertEqual(disk.listing(root), [f'{"":>10}  a/', f'{0:>10}  b.txt'])
            self.assertIn(f'{5:>10}  a/one.txt', disk.listing(root, recursive=True))
            with self.assertRaises(device.DeviceError):
                disk.remove(root / 'a')
            self.assertEqual(disk.remove(root / 'a', recursive=True), 1)
            self.assertEqual(disk.remove(root / 'b.txt'), 1)
            self.assertEqual(list(root.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
