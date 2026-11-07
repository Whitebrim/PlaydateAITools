import unittest

from pdtools import trace


class ParseLog(unittest.TestCase):
    def test_samples_keep_their_place_among_the_lines(self):
        log = ('pdt base 0x60001235\r\n~tr: 0x1300\tgameTask\npdt ma~tr: 0x0800f000\nrk busy\r\n'
               '~tr: 0x1400\npdt done\n~tr: 0x0803d76a\tIDLE\n~tr: 0x0803d770\n')
        samples, base = trace.parse_log(log)
        self.assertEqual(base, 0x60001235)
        # The sample inside "pdt mark busy" came before the line ended: it is the segment before's. A sample without
        # a task's name is the previous one's task.
        self.assertEqual(samples, [('start', 0x1300, 'gameTask'), ('start', 0x0800f000, 'gameTask'),
                                   ('busy', 0x1400, 'gameTask'), ('end', 0x0803d76a, 'IDLE'), ('end', 0x0803d770, 'IDLE')])

    def test_no_base_and_no_task_yet(self):
        self.assertEqual(trace.parse_log('~tr: 0x1\n'), ([('start', 1, '?')], None))


class FakeFirmware:
    def name(self, address):
        return 'fw:memcpy' if 0x08001000 <= address < 0x08001100 else None


class PlaceOf(unittest.TestCase):
    BASE, END = 0x60000000, 0x10000

    def place(self, pc, base=BASE):
        return trace.place_of(pc, base, self.END, FakeFirmware())

    def test_game_at_its_elf_addresses(self):
        # What the sampler gives: the selftest's sinf as 0xf914, the game loaded at 0x60000000.
        self.assertEqual(self.place(0xf914), ('game', 0xf914))
        self.assertEqual(self.place(0xf914, base=None), ('game', 0xf914))

    def test_game_where_it_was_loaded(self):
        self.assertEqual(self.place(0x60000100), ('game', 0x100))
        self.assertEqual(self.place(0x60000100, base=None), ('other', 'other:60000000'))

    def test_firmware_by_name_and_by_range(self):
        self.assertEqual(self.place(0x08001010), ('fw', 'fw:memcpy'))
        self.assertEqual(self.place(0x08100010), ('fw', 'fw:flash?8100000'))
        self.assertEqual(self.place(0x24001010), ('fw', 'fw:ram?24001000'))

    def test_other(self):
        self.assertEqual(self.place(0x90000000), ('other', 'other:90000000'))


if __name__ == '__main__':
    unittest.main()
