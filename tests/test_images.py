import tempfile
import unittest
from pathlib import Path

from pdtools import images


class Pbm(unittest.TestCase):
    def read(self, raw):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'shot.pbm'
            path.write_bytes(raw)
            img = images.read_pbm(path)
            img.load()
            return img

    def test_binary(self):
        # In PBM 1 is black: row 0 black then white, row 1 four white, eight black, four white.
        img = self.read(b'P4\n16 2\n' + bytes([0xFF, 0x00, 0x0F, 0xF0]))
        self.assertEqual(img.size, (16, 2))
        self.assertEqual([img.getpixel((x, 0)) for x in (0, 7, 8, 15)], [0, 0, 255, 255])
        self.assertEqual([img.getpixel((x, 1)) for x in (0, 4, 11, 12)], [255, 0, 0, 255])

    def test_comment_in_header(self):
        img = self.read(b'P4\n# pdtools\n8 1\n' + bytes([0x80]))
        self.assertEqual([img.getpixel((x, 0)) for x in (0, 1)], [0, 255])


class FrameBuffer(unittest.TestCase):
    def test_one_is_white(self):
        img = images.from_bits(bytes([0x80]) + bytes(images.WIDTH * images.HEIGHT // 8 - 1))
        self.assertEqual((img.getpixel((0, 0)), img.getpixel((1, 0))), (255, 0))


if __name__ == '__main__':
    unittest.main()
