import unittest

from pdtools import perf

LOG = '''pdt ready
pdt fps 50.0 frame 20.00/19.81/20.20 ms | work 0.00 | draw 0.01
pdt perf level 1 frames 101 fps 50.0 avg 19.98 p50 20.12 p95 20.12 max 20.24 ms | work 0.00 | draw 0.01
pdt perf bu~tr: 0x6001f2a4\tgameTask
sy frames 10 fps 25.0 avg 40.00 p50 40.12 p95 41.00 max 45.00 ms | ai move 30.50
pdt done
'''


class Parse(unittest.TestCase):
    def test_segments(self):
        data = perf.parse(LOG)
        self.assertEqual([s['name'] for s in data['segments']], ['level 1', 'busy'])
        self.assertEqual(data['segments'][0]['frames'], 101)
        self.assertEqual(data['segments'][0]['sections'], {'work': 0.0, 'draw': 0.01})
        self.assertEqual(data['segments'][1]['sections'], {'ai move': 30.5})
        self.assertEqual(data['segments'][1]['max'], 45.0)

    def test_fps(self):
        fps = perf.parse(LOG)['fps']
        self.assertEqual(len(fps), 1)
        self.assertEqual((fps[0]['fps'], fps[0]['min'], fps[0]['max']), (50.0, 19.81, 20.2))

    def test_summary(self):
        self.assertIn('level 1', perf.summary(LOG))
        self.assertIn('no "pdt fps"', perf.summary('hello\n'))


if __name__ == '__main__':
    unittest.main()
