"""Where the device's time went, from the console's PC sampler.

`trace N` makes the firmware print the instruction under way every N ms ("~tr: 0x<pc>\t<task>",
gameTask = the game); `pdtool device log --trace 10` captures it together with the game's log.
The game's instructions are mapped to the functions of its ELF (pdtools.h logs
"pdt base 0x..." = the address of pdt_init in memory, which gives the load offset), the
firmware's to the SDK's bin/symbols.db. Segments follow the game's "pdt mark NAME" lines.

Use "trace 10" (once "trace 5" crashed the firmware on a HoMM2 test).
"""
import bisect
import collections
import re
import sqlite3
import subprocess
from pathlib import Path

from . import config


def elf_functions(elf):
    nm = config.arm_tool('nm')
    if nm is None:
        raise SystemExit('arm-none-eabi-nm not found (set ARM_TOOLCHAIN)')
    out = subprocess.check_output([str(nm), '-C', '-S', '-n', str(elf)], text=True, errors='replace')
    funcs = []
    for line in out.splitlines():
        m = re.match(r'^([0-9a-fA-F]+) (?:([0-9a-fA-F]+) )?([a-zA-Z]) (.*)$', line)
        if m and m.group(3) in 'tTwW':
            funcs.append((int(m.group(1), 16), int(m.group(2) or '0', 16), m.group(4)))
    funcs.sort()
    return funcs


def symbol_address(elf, name):
    nm = config.arm_tool('nm')
    out = subprocess.check_output([str(nm), str(elf)], text=True, errors='replace')
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == name:
            return int(parts[0], 16)
    return None


class Firmware:
    def __init__(self):
        db_path = config.sdk_path() / 'bin' / 'symbols.db'
        self.tables = []
        if not db_path.exists():
            return
        db = sqlite3.connect(str(db_path))
        for hw in (0, 1):
            rows = db.execute('select low, size, name from functions where hw_id = ? order by low', (hw,)).fetchall()
            self.tables.append(([r[0] for r in rows], rows))

    def name(self, addr):
        for lows, rows in self.tables:
            i = bisect.bisect_right(lows, addr) - 1
            if i >= 0 and addr < rows[i][0] + rows[i][1]:
                return 'fw:' + rows[i][2]
        return 'fw:?%06x' % (addr >> 8 << 8)


def analyze(log, elf, segment_filter='all', top=40, base_symbol='pdt_init', lines_of=None):
    funcs = elf_functions(elf)
    starts = [f[0] for f in funcs]
    text_end = max(a + s for a, s, _ in funcs) if funcs else 0
    base_elf = symbol_address(elf, base_symbol)
    firmware = Firmware()

    base = None
    segment = 'start'
    counts = collections.defaultdict(collections.Counter)
    tasks = collections.defaultdict(collections.Counter)
    addresses = collections.defaultdict(collections.Counter)
    # The firmware prints its samples in the middle of the game's lines ("pdt ma~tr: 0x...\nrk x"):
    # take each sample out of the text, leaving a \x00 where it was, so the game's lines (the
    # "pdt mark" segments) come back whole and every sample keeps its place among them.
    trace_re = re.compile(r'~tr: 0x([0-9a-fA-F]+)(?:\t(\S+))?\n?')
    samples = []

    def take(m):
        samples.append((int(m.group(1), 16), m.group(2) or '(isr)'))
        return '\x00'

    raw = Path(log).read_text(encoding='utf-8', errors='replace').replace('\r', '')
    raw = trace_re.sub(take, raw)
    events = []
    for line in raw.split('\n'):
        text = line.replace('\x00', '')
        events.extend([None] * line.count('\x00'))
        events.append(text)
    taken = iter(samples)
    for line in events:
        if line is not None:
            mm = re.search(r'pdt base 0x([0-9a-fA-F]+)', line)
            if mm and base_elf is not None:
                base = (int(mm.group(1), 16) & ~1) - (base_elf & ~1)
            mm = re.search(r'pdt mark (.+)$', line)
            if mm:
                segment = mm.group(1).strip()
            if 'pdt done' in line:
                segment = 'end'
            continue
        pc, task = next(taken)
        tasks[segment][task] += 1
        off = None
        if pc < text_end:
            off = pc
        elif base is not None and base <= pc < base + text_end:
            off = pc - base
        if off is not None:
            i = bisect.bisect_right(starts, off) - 1
            name = funcs[i][2] if i >= 0 and off < funcs[i][0] + max(funcs[i][1], 2) else 'game:?%x' % off
            counts[segment][name] += 1
            addresses[segment][(name, off)] += 1
        elif 0x08000000 <= pc < 0x08200000:
            counts[segment][firmware.name(pc)] += 1
        else:
            counts[segment]['other:%x' % (pc >> 16 << 16)] += 1

    report = [f'load offset 0x{base or 0:x} ({base_symbol} {"found" if base_elf is not None else "NOT in the ELF"})']
    for seg, counter in counts.items():
        if segment_filter != 'all' and segment_filter.lower() not in seg.lower():
            continue
        total = sum(counter.values())
        report.append(f'\n== {seg}: {total} samples; tasks: ' + ', '.join('%s %d' % kv for kv in tasks[seg].most_common(6)))
        for name, n in counter.most_common(top):
            report.append('%6d %5.1f%%  %s' % (n, 100.0 * n / total, name[:150]))
        if lines_of:
            hot = sorted(((off, n) for (name, off), n in addresses[seg].items() if lines_of in name), key=lambda kv: -kv[1])[:60]
            if hot:
                a2l = config.arm_tool('addr2line')
                out = subprocess.check_output([str(a2l), '-e', str(elf), '-i', '-p', '-C', '-f'] + ['0x%x' % o for o, _ in hot],
                                              text=True, errors='replace')
                merged = []
                for line in out.strip().split('\n'):
                    if line.startswith(' (inlined by)') and merged:
                        merged[-1] += '  <= ' + line.strip()[len('(inlined by) '):]
                    else:
                        merged.append(line)
                report.append(f'  lines of {lines_of}:')
                for (off, n), text in zip(hot, merged):
                    report.append('  %5d  %06x  %s' % (n, off, text[:300]))
    return '\n'.join(report)
