"""Frame-time numbers out of a pdtools.h log ("pdt fps" every second, "pdt perf" per segment)."""
import re

from . import logtext

FPS_RE = re.compile(r'pdt fps ([\d.]+) frame ([\d.]+)/([\d.]+)/([\d.]+) ms(.*)$')
# A segment's name may have spaces ("mark level 1").
PERF_RE = re.compile(r'pdt perf (.+?) frames (\d+) fps ([\d.]+) avg ([\d.]+) p50 ([\d.]+) p95 ([\d.]+) max ([\d.]+) ms(.*)$')


def _sections(tail):
    out = {}
    for part in tail.split('|'):
        part = part.strip()
        if part:
            name, _, value = part.rpartition(' ')
            try:
                out[name] = float(value)
            except ValueError:
                pass
    return out


def parse(text):
    """{'fps': [dict per "pdt fps" line], 'segments': [dict per "pdt perf" line]}"""
    fps, segments = [], []
    # A log captured with --trace has the PC samples in the middle of these lines.
    for line in logtext.strip_samples(text).splitlines():
        m = PERF_RE.search(line)
        if m:
            segments.append({'name': m.group(1), 'frames': int(m.group(2)), 'fps': float(m.group(3)), 'avg': float(m.group(4)),
                             'p50': float(m.group(5)), 'p95': float(m.group(6)), 'max': float(m.group(7)),
                             'sections': _sections(m.group(8))})
            continue
        m = FPS_RE.search(line)
        if m:
            fps.append({'fps': float(m.group(1)), 'avg': float(m.group(2)), 'min': float(m.group(3)), 'max': float(m.group(4)),
                        'sections': _sections(m.group(5))})
    return {'fps': fps, 'segments': segments}


def summary(text):
    data = parse(text)
    lines = []
    if data['segments']:
        lines.append('%-24s %7s %6s %8s %7s %7s %7s  sections (ms/frame)' % ('segment', 'frames', 'fps', 'avg ms', 'p50', 'p95', 'max'))
        for s in data['segments']:
            sec = '  '.join(f'{k} {v:.2f}' for k, v in s['sections'].items())
            lines.append('%-24s %7d %6.1f %8.2f %7.2f %7.2f %7.2f  %s' % (s['name'][:24], s['frames'], s['fps'], s['avg'], s['p50'],
                                                                         s['p95'], s['max'], sec))
    elif data['fps']:
        values = [f['fps'] for f in data['fps']]
        lines.append(f'{len(values)} reports: fps min {min(values):.1f}, avg {sum(values) / len(values):.1f}, max {max(values):.1f}')
    else:
        lines.append('no "pdt fps" / "pdt perf" lines (is the game built with pdtools.h?)')
    return '\n'.join(lines)
