import unittest

from pdtools import device


class ScreenData(unittest.TestCase):
    HEAD = b'\r\n~screen:\n'

    def test_waits_for_every_byte(self):
        body = bytes(range(256)) * 46 + bytes(device.SCREEN_BYTES - 256 * 46)
        self.assertIsNone(device.screen_data(self.HEAD + body[:-1]))
        self.assertEqual(device.screen_data(self.HEAD + body), body)
        self.assertEqual(device.screen_data(self.HEAD + body + b'more'), body)

    def test_first_bytes_may_look_like_line_ends(self):
        # A frame buffer starting with 0x0a 0x0d: only the one newline after the marker is the protocol's.
        body = b'\n\r' + bytes(device.SCREEN_BYTES - 2)
        self.assertEqual(device.screen_data(b'~screen:\n' + body), body)

    def test_no_marker(self):
        self.assertIsNone(device.screen_data(bytes(device.SCREEN_BYTES + 100)))


class Dangerous(unittest.TestCase):
    def test_refused(self):
        for word in ('factoryreset', 'FORMATDATA', 'fwup', 'bootdisk', 'settime', 'hibernate', 'esp', 'espreset'):
            self.assertTrue(device.is_dangerous(word), word)

    def test_allowed(self):
        for word in ('run', 'screen', 'btn', 'msg', 'trace', 'stoptrace', 'datadisk', 'version', 'help'):
            self.assertFalse(device.is_dangerous(word), word)


class RunPath(unittest.TestCase):
    def test_no_leading_slash(self):
        self.assertEqual(device.run_path_for('Game.pdx'), 'Games/User/Game.pdx')
        self.assertEqual(device.run_path_for('Game', '/Games/User/'), 'Games/User/Game.pdx')


if __name__ == '__main__':
    unittest.main()
