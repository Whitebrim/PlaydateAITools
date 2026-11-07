"""The Playdate's USB serial console (USB CDC, VID 0x1331 PID 0x5740).

Everything the console offers is in `pdtool device cmd help`. Commands this module
uses: echo off, version, screen, btn, changecrank, accel, run, trace/stoptrace, msg,
datadisk (see disk.py).
"""
import codecs
import re
import time

try:
    import serial
    import serial.tools.list_ports
except ImportError:  # pragma: no cover
    raise SystemExit('pyserial is missing: python -m pip install pyserial')

from . import logtext

VID, PID = 0x1331, 0x5740

# Console commands that erase, reflash, reboot into recovery or change the device's state for good (its clock,
# hibernation): never sent unless asked for by name. Every command of the Wi-Fi chip (esp...) counts.
DANGEROUS = {'bootdisk', 'factoryreset', 'formatdata', 'fwup', 'settime', 'hibernate'}


def is_dangerous(word: str) -> bool:
    word = word.lower()
    return word in DANGEROUS or word.startswith('esp')


SCREEN_BYTES = 400 * 240 // 8
SCREEN_MARKER = b'~screen:'


def screen_data(buf: bytes):
    """The frame buffer in an answer to `screen` once all of it has come: the firmware sends "~screen:", one
    newline, then the 12,000 bytes (whatever values the first ones have). None while some are missing."""
    i = buf.find(SCREEN_MARKER)
    if i < 0:
        return None
    start = i + len(SCREEN_MARKER) + 1
    if len(buf) - start < SCREEN_BYTES:
        return None
    return bytes(buf[start:start + SCREEN_BYTES])


class DeviceError(Exception):
    pass


def find_port():
    for p in serial.tools.list_ports.comports():
        if p.vid == VID and p.pid == PID:
            return p.device
    return None


def _open(port):
    return serial.Serial(port, 115200, timeout=0.05, write_timeout=3, rtscts=True)


def wait_port(timeout=30.0):
    """The console's port once it can be opened (the device reappears a few seconds after a reboot)."""
    deadline = time.time() + timeout
    busy = None
    while True:
        port = find_port()
        if port:
            try:
                _open(port).close()
                return port
            except serial.SerialException as e:
                busy = (port, e)
        if time.time() >= deadline:
            break
        time.sleep(0.5)
    if busy:
        raise DeviceError(f'{busy[0]} is busy ({busy[1]}). A running Playdate Simulator connects to the device and holds '
                          'the port: close it (pdtool sim kill), or close Mirror / other serial tools.')
    raise DeviceError('No Playdate on USB (VID 1331, PID 5740). Is it plugged in, unlocked and not in disk mode?')


class Console:
    """An open console session: `with Console() as c: print(c.command('version'))`."""

    def __init__(self, timeout=30.0, allow_dangerous=False):
        self.port = wait_port(timeout)
        self.s = _open(self.port)
        self.allow_dangerous = allow_dangerous
        self.s.write(b'echo off\n')
        time.sleep(0.2)
        self.s.reset_input_buffer()

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def send(self, line: str):
        words = line.strip().split()
        if words and is_dangerous(words[0]) and not self.allow_dangerous:
            raise DeviceError(f'refusing to send "{words[0]}" (it erases, reflashes, reboots into recovery or changes the '
                              'device for good); pass --dangerous if that is really wanted')
        self.s.write((line.rstrip('\r\n') + '\n').encode('utf-8'))

    def read_for(self, seconds: float) -> bytes:
        out = bytearray()
        deadline = time.time() + seconds
        while time.time() < deadline:
            out += self.s.read(65536)
        return bytes(out)

    def command(self, line: str, seconds: float = 1.5) -> str:
        self.send(line)
        return self.read_for(seconds).decode('utf-8', 'replace')

    def screen(self, timeout: float = 10.0) -> bytes:
        """The 400x240 frame buffer: 50 bytes per row, MSB first, 1 = white."""
        self.s.reset_input_buffer()
        self.send('screen')
        buf = bytearray()
        deadline = time.time() + timeout
        while time.time() < deadline:
            buf += self.s.read(65536)
            data = screen_data(buf)
            if data is not None:
                return data
        raise DeviceError(f'no screen data ({len(buf)} bytes)')

    def press(self, spec: str, delay_ms: int = 250) -> str:
        """Presses buttons in turn. Tokens:
           a b up down left right menu   press and release
           +a / -a                       hold down / let go
           a:800                         hold for 800 ms
           crank+90 / crank-45           turn the crank (changecrank)
           wait / wait500                pause 1 s / 500 ms
        """
        out = []
        for token in spec.split():
            t = token.lower()
            m = re.fullmatch(r'wait(\d*)', t)
            if m:
                time.sleep(int(m.group(1)) / 1000.0 if m.group(1) else 1.0)
                continue
            m = re.fullmatch(r'crank([+-]?\d+(?:\.\d+)?)', t)
            if m:
                # The firmware refuses a '+' sign.
                self.send(f'changecrank {float(m.group(1)):g}')
            elif t[0] in '+-':
                self.send(f'btn {t}')
            else:
                m = re.fullmatch(r'(\w+):(\d+)', t)
                if m:
                    self.send(f'btn +{m.group(1)}')
                    time.sleep(int(m.group(2)) / 1000.0)
                    self.send(f'btn -{m.group(1)}')
                else:
                    self.send(f'btn +{t}')
                    time.sleep(0.08)
                    self.send(f'btn -{t}')
            time.sleep(delay_ms / 1000.0)
            out.append(self.s.read(65536).decode('utf-8', 'replace'))
        return ''.join(out)

    def capture(self, log_path, run_path=None, trace_ms=0, until=None, timeout=60.0, echo='notable', on_line=None):
        """Writes everything the console prints to log_path while a game runs.
        echo: 'all' prints every line, 'notable' those of pdtools.h and the errors (logtext.notable()), None nothing.
        Returns 'matched' when a line matched `until`, 'timeout' otherwise."""
        pattern = re.compile(until) if until else None
        result = 'timeout'
        # A UTF-8 letter may come in two reads.
        decoder = codecs.getincrementaldecoder('utf-8')('replace')
        with open(log_path, 'w', encoding='utf-8', newline='') as log:
            if trace_ms:
                self.send(f'trace {int(trace_ms)}')
            if run_path:
                self.send(f'run {run_path}')
            deadline = time.time() + timeout
            pending = ''
            try:
                while time.time() < deadline:
                    data = self.s.read(65536)
                    if not data:
                        continue
                    text = decoder.decode(data)
                    log.write(text)
                    log.flush()
                    # The PC sampler's lines come in the middle of the game's ("pdt rea~tr: 0x...\ndy"): the lines
                    # are read without them ("pdt ready" and "pdt done" must be whole); the log keeps them for
                    # pdtool trace. A sample not yet complete waits in `pending`.
                    pending = logtext.strip_samples(pending + text, complete_only=True)
                    *lines, pending = pending.split('\n')
                    for line in lines:
                        line = line.rstrip('\r')
                        if line.strip() and (echo == 'all' or (echo == 'notable' and logtext.notable(line))):
                            print(line, flush=True)
                        if on_line:
                            on_line(line)
                        if pattern and pattern.search(line):
                            result = 'matched'
                    if result == 'matched':
                        break
            finally:
                if trace_ms:
                    self.send('stoptrace')
                    log.write(decoder.decode(self.read_for(0.5)))
                log.write(decoder.decode(b'', final=True))
        return result


def version_info() -> dict:
    with Console() as c:
        text = c.command('version', 1.0)
    info = {}
    for line in text.splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            info[key.strip()] = value.strip()
    return info


def run_path_for(pdx_name: str, folder: str = 'Games/User') -> str:
    """Console path of an installed game: data-partition paths take no leading slash."""
    name = pdx_name if pdx_name.endswith('.pdx') else pdx_name + '.pdx'
    return f'{folder.strip("/")}/{name}'
