"""Where the device's time went, from the console's PC sampler.

`trace N` makes the firmware print the instruction under way every N ms ("~tr: 0x<pc>\t<task>",
gameTask = the game); `pdtool device run --trace 10` captures it together with the game's log.
The task's name comes only when it changes: a sample without one is the previous one's task.
The game's instructions come at their addresses in the ELF, not where the game was loaded (the
selftest's sinf came as 0xf914 with the game at 0x60000000, pdt_init at 0x60001691): a PC under
the ELF's size is the game's; one where it was loaded (pdtools.h logs "pdt base 0x...", the address
of pdt_init) would count too. The firmware's are looked up in the SDK's bin/symbols.db (none of
them is under 64 KB). Segments follow the game's "pdt mark NAME" lines.

Use "trace 10" (once "trace 5" crashed the firmware on a HoMM2 test).
"""
import bisect
import collections
import re
import sqlite3
import subprocess
from pathlib import Path

from . import config, logtext

# Where the firmware's code is when symbols.db does not name it: the Rev A's internal flash, the Rev B's RAM.
FIRMWARE_RANGES = ((0x08000000, 0x08200000, 'flash'), (0x24000000, 0x24100000, 'ram'))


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
        """The firmware function at addr ("fw:name"), or None where symbols.db has none."""
        for lows, rows in self.tables:
            i = bisect.bisect_right(lows, addr) - 1
            if i >= 0 and addr < rows[i][0] + rows[i][1]:
                return 'fw:' + rows[i][2]
        return None


def parse_log(text):
    """The samples of a log in their order among the game's lines: [(segment, pc, task)], and the address of the
    base symbol in memory from the "pdt base" line (None without one)."""
    # The firmware prints its samples in the middle of the game's lines ("pdt ma~tr: 0x...\nrk x"):
    # take each sample out of the text, leaving a \x00 where it was, so the game's lines (the
    # "pdt mark" segments) come back whole and every sample keeps its place among them.
    samples = []
    task = ['?']  # the firmware names the task only when it changes

    def take(m):
        if m.group(2):
            task[0] = m.group(2)
        samples.append((int(m.group(1), 16), task[0]))
        return '\x00'

    raw = logtext.SAMPLE_RE.sub(take, text.replace('\r', ''))
    events = []
    for line in raw.split('\n'):
        events.extend([None] * line.count('\x00'))
        events.append(line.replace('\x00', ''))
    base_address = None
    segment = 'start'
    taken = iter(samples)
    out = []
    for line in events:
        if line is not None:
            mm = re.search(r'pdt base 0x([0-9a-fA-F]+)', line)
            if mm:
                base_address = int(mm.group(1), 16)
            mm = re.search(r'pdt mark (.+)$', line)
            if mm:
                segment = mm.group(1).strip()
            if 'pdt done' in line:
                segment = 'end'
            continue
        pc, task = next(taken)
        out.append((segment, pc, task))
    return out, base_address


def place_of(pc, base, text_end, firmware=None):
    """('game', offset in the ELF), ('fw', name) or ('other', name) for a sampled PC: the game's come at their
    address in the ELF (under its size), or where it was loaded (base) if ever."""
    if pc < text_end:
        return 'game', pc
    if base is not None and base <= pc < base + text_end:
        return 'game', pc - base
    name = firmware.name(pc) if firmware is not None else None
    if name:
        return 'fw', name
    for low, high, what in FIRMWARE_RANGES:
        if low <= pc < high:
            return 'fw', 'fw:%s?%06x' % (what, pc >> 8 << 8)
    return 'other', 'other:%x' % (pc >> 16 << 16)


def analyze(log, elf, segment_filter='all', top=40, base_symbol='pdt_init', lines_of=None):
    funcs = elf_functions(elf)
    starts = [f[0] for f in funcs]
    text_end = max(a + s for a, s, _ in funcs) if funcs else 0
    base_elf = symbol_address(elf, base_symbol)
    firmware = Firmware()

    samples, base_address = parse_log(Path(log).read_text(encoding='utf-8', errors='replace'))
    base = (base_address & ~1) - (base_elf & ~1) if base_address is not None and base_elf is not None else None
    counts = collections.defaultdict(collections.Counter)
    tasks = collections.defaultdict(collections.Counter)
    addresses = collections.defaultdict(collections.Counter)
    for segment, pc, task in samples:
        tasks[segment][task] += 1
        kind, where = place_of(pc, base, text_end, firmware)
        if kind == 'game':
            i = bisect.bisect_right(starts, where) - 1
            name = funcs[i][2] if i >= 0 and where < funcs[i][0] + max(funcs[i][1], 2) else 'game:?%x' % where
            counts[segment][name] += 1
            addresses[segment][(name, where)] += 1
        else:
            counts[segment][where] += 1

    if base is not None:
        report = [f'load offset 0x{base:x} ({base_symbol} found)']
    else:
        why = f'{base_symbol} is not in the ELF' if base_elf is None else 'no "pdt base" line in the log'
        report = [f'load offset unknown ({why}): the game\'s samples come at their ELF addresses anyway']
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
