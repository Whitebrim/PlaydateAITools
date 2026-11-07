import re
import unittest

from pdtools import logtext


class StripSamples(unittest.TestCase):
    def test_sample_in_the_middle_of_a_line(self):
        self.assertEqual(logtext.strip_samples('pdt rea~tr: 0x6001f2a4\tgameTask\ndy\npdt done\n'), 'pdt ready\npdt done\n')

    def test_sample_without_task_and_crlf(self):
        self.assertEqual(logtext.strip_samples('a~tr: 0x10\r\nb'), 'ab')

    def test_complete_only_keeps_a_sample_on_its_way(self):
        partial = 'pdt ready\n~tr: 0x6001'
        self.assertEqual(logtext.strip_samples(partial, complete_only=True), partial)
        self.assertEqual(logtext.strip_samples(partial + 'f2a4\tgameTask\n', complete_only=True), 'pdt ready\n')


class Notable(unittest.TestCase):
    def test_lines_of_pdtools_but_fps(self):
        self.assertTrue(logtext.notable('pdt mark idle'))
        self.assertTrue(logtext.notable("pdt failed waitfor 'x': not logged in time"))
        self.assertFalse(logtext.notable('pdt fps 50.0 frame 20.00/19.81/20.20 ms | work 0.00'))

    def test_trouble(self):
        self.assertTrue(logtext.notable('Error: file not found'))
        self.assertTrue(logtext.notable('assertion failed in map.cpp'))
        self.assertFalse(logtext.notable('loading map'))


class Failures(unittest.TestCase):
    def test_reasons(self):
        log = ("pdt ready\r\npdt failed waitfor 'x': not logged in time\r\n"
               'pdt fai~tr: 0x1\tgameTask\nled the game said no\npdt failed\n')
        self.assertEqual(logtext.failures(log), ["waitfor 'x': not logged in time", 'the game said no', ''])

    def test_none(self):
        self.assertEqual(logtext.failures('pdt ready\npdt done\n'), [])

    def test_script_end(self):
        end = re.compile(logtext.SCRIPT_END)
        self.assertTrue(end.search('pdt done'))
        self.assertTrue(end.search('pdt failed waitfor x'))
        self.assertFalse(end.search('pdt mark done'))


if __name__ == '__main__':
    unittest.main()
