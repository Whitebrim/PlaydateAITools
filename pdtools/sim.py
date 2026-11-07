"""The Playdate Simulator: run a .pdx with a test script, collect its log and screenshots.

The Simulator writes nothing to stdout and keeps no log file, so a game built with
runtime/pdtools.h logs into its Data folder (Data/<bundleID>/pdt/log.txt) and saves its
screenshots there; that folder is where scripts go too.

A running Simulator connects to a USB Playdate and holds its serial port: stop it before
using `pdtool device`.
"""
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import config, images, logtext

PDT = 'pdt'


def data_dir(pdx) -> Path:
    return config.sim_data_dir(config.bundle_id(Path(pdx)))


def running_pids():
    if config.IS_WIN:
        out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq PlaydateSimulator.exe', '/FO', 'CSV', '/NH'],
                             capture_output=True, text=True).stdout
        return [int(line.split('","')[1]) for line in out.splitlines() if line.startswith('"PlaydateSimulator.exe"')]
    out = subprocess.run(['pgrep', '-f', 'Playdate Simulator|PlaydateSimulator'], capture_output=True, text=True).stdout
    return [int(p) for p in out.split()]


def kill_all(timeout=10.0):
    """Stops every running Simulator and waits until they are gone (they hold their files until then)."""
    pids = running_pids()
    for pid in pids:
        if config.IS_WIN:
            subprocess.run(['taskkill', '/PID', str(pid), '/F'], capture_output=True)
        else:
            subprocess.run(['kill', str(pid)])
    deadline = time.time() + timeout
    while pids and running_pids() and time.time() < deadline:
        time.sleep(0.2)
    return pids


def launch(pdx) -> subprocess.Popen:
    exe = config.simulator_exe()
    if config.IS_MAC:
        exe = exe / 'Contents' / 'MacOS' / 'Playdate Simulator'
    if not exe.exists():
        raise SystemExit(f'no Simulator at {exe} (set PLAYDATE_SDK_PATH)')
    # The Simulator leaves a .sentry-native folder in its working directory: keep it out of the project.
    cwd = Path(tempfile.gettempdir()) / 'pdtools-sim'
    cwd.mkdir(exist_ok=True)
    return subprocess.Popen([str(exe), str(Path(pdx).resolve())], cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(proc: subprocess.Popen):
    if proc.poll() is None:
        if config.IS_WIN:
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/F'], capture_output=True)
        else:
            proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


def put_files(data: Path, files):
    """Copies files into the game's Data folder. Returns [(copy, what it replaced: a path in a temporary folder, or
    None)] for restore_files()."""
    placed = []
    backups = None
    for f in files:
        dest = data / Path(f).name
        saved = None
        if dest.exists():
            backups = backups or Path(tempfile.mkdtemp(prefix='pdtool-replaced-'))
            saved = backups / dest.name
            shutil.move(str(dest), str(saved))
        shutil.copyfile(f, dest)
        placed.append((dest, saved))
    return placed


def restore_files(placed):
    """Takes the copies of put_files() away and puts back the files they replaced."""
    for dest, saved in placed:
        if dest.exists():
            dest.unlink()
        if saved is not None:
            shutil.move(str(saved), str(dest))
            if not any(saved.parent.iterdir()):
                saved.parent.rmdir()


def run(pdx, script=None, seconds=60.0, until=logtext.SCRIPT_END, out=None, keep_open=False, echo='notable', files=(),
        others='refuse'):
    """Starts the game in the Simulator (with a test script), waits for `until` in its log or the time
    limit, stops the Simulator, and turns the screenshots into PNGs in `out`.
    echo: 'all' prints every line of the log, 'notable' those of pdtools.h and the errors, None nothing.
    files: copied into the game's Data folder for the run; what they replace comes back afterwards.
    others: what to do about Simulators running already: 'refuse', 'kill' them, or run 'beside' them.
    Returns {'matched': bool, 'log': text, 'shots': [png paths], 'closed': bool, 'kept': [(copy, original)]}."""
    pdx = Path(pdx).resolve()
    running = running_pids()
    if running and others != 'beside':
        # One that runs the same game shares its Data folder: the script, the log, the saves.
        if others != 'kill':
            raise SystemExit(f'a Simulator is running already (pids {running}): close it, pass --kill to stop it first, or '
                             '--beside to run next to it (on the same game they share the Data folder: script, log, saves)')
        kill_all()
    data = data_dir(pdx)
    pdt = data / PDT
    pdt.mkdir(parents=True, exist_ok=True)
    for old in list(pdt.glob('shot_*.pbm')) + [pdt / 'log.txt', pdt / 'script.txt']:
        try:
            if old.exists():
                old.unlink()
        except PermissionError:
            raise SystemExit(f'{old} is open in another Simulator running this game: the two would share the script '
                             'and the log. Stop it (--kill) or run another game beside it')
    if script:
        shutil.copyfile(script, pdt / 'script.txt')
    placed = put_files(data, files)

    pattern = re.compile(until) if until else None
    log_path = pdt / 'log.txt'
    proc = launch(pdx)
    matched = False
    closed = False
    seen = 0
    deadline = time.time() + seconds
    try:
        while time.time() < deadline:
            time.sleep(0.25)
            if log_path.exists():
                text = log_path.read_text(encoding='utf-8', errors='replace')
                new = text[seen:]
                cut = new.rfind('\n')
                if cut >= 0:
                    for line in new[:cut].split('\n'):
                        if echo == 'all' or (echo == 'notable' and logtext.notable(line)):
                            print(line, flush=True)
                        if pattern and pattern.search(line):
                            matched = True
                    seen += cut + 1
            closed = proc.poll() is not None
            if matched or closed:
                break
    finally:
        if not keep_open:
            stop(proc)
            restore_files(placed)
        script_left = pdt / 'script.txt'
        if script_left.exists():
            script_left.unlink()

    shots = []
    out = Path(out or Path.cwd() / 'pdt-out')
    for pbm in sorted(pdt.glob('shot_*.pbm')):
        shots.append(images.save_png(images.read_pbm(pbm), out / (pbm.stem[5:] + '.png')))
    log = log_path.read_text(encoding='utf-8', errors='replace') if log_path.exists() else ''
    if log:
        out.mkdir(parents=True, exist_ok=True)
        (out / 'log.txt').write_text(log, encoding='utf-8')
    return {'matched': matched, 'log': log, 'shots': shots, 'closed': closed, 'kept': placed if keep_open else []}
