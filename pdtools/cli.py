"""pdtool: build, run, test and profile Playdate games in the Simulator and on a USB-connected Playdate."""
import argparse
import shutil
import sys
import time
from pathlib import Path

from . import config


def _device():
    from . import device
    return device


def cmd_doctor(a):
    ok = lambda p: 'OK ' if p else '-- '
    sdk = config.sdk_path()
    print(ok(sdk.exists()), 'SDK', sdk, config.sdk_version())
    print(ok(config.sdk_tool('pdc').exists()), 'pdc', config.sdk_tool('pdc'))
    print(ok(config.simulator_exe().exists()), 'Simulator', config.simulator_exe())
    print(ok(config.cmake_exe()), 'cmake', config.cmake_exe())
    print(ok(config.ninja_exe()), 'ninja', config.ninja_exe())
    if config.IS_WIN:
        print(ok(config.vs_install()), 'Visual Studio', config.vs_install())
        if config.vs_install():
            _doctor_msvc_language()
    print(ok(config.arm_toolchain_bin()), 'arm-none-eabi-gcc', config.arm_toolchain_bin())
    for mod in ('serial', 'PIL'):
        try:
            __import__(mod)
            print('OK ', 'python module', mod)
        except ImportError:
            print('-- ', 'python module', mod, '(python -m pip install -r requirements.txt)')
    from . import sim
    pids = sim.running_pids()
    if pids:
        print('!! ', 'Simulator running (pids %s): it holds the device\'s serial port' % pids)
    try:
        dev = _device()
        port = dev.find_port()
        if port is None:
            print('-- ', 'Playdate: not on USB')
        else:
            info = dev.version_info()
            print('OK ', 'Playdate on', port, 'target', info.get('target'), 'SDK', info.get('SDK'), 'serial', info.get('serial#'))
    except Exception as e:  # noqa: BLE001 - doctor reports, never fails
        print('-- ', 'Playdate:', e)


def _doctor_msvc_language():
    """The compiler's language, as its /showIncludes lines show it (pdtools/build.py: header dependencies)."""
    import ctypes
    import os
    from . import build
    try:
        env = dict(os.environ)
        env.update(config.msvc_env())
        prefix = build.showincludes_prefix(env)
    except (SystemExit, OSError) as e:
        print('-- ', 'MSVC:', e)
        return
    if prefix is None:
        print('-- ', 'MSVC: cl did not answer /showIncludes')
    elif prefix == b'Note: including file: ':
        print('OK ', 'MSVC messages in English')
    else:
        try:
            shown = prefix.decode('utf-8')
        except UnicodeDecodeError:
            shown = prefix.decode('cp%d' % ctypes.windll.kernel32.GetOEMCP(), 'replace')
        print('!! ', f'MSVC messages in another language ("{shown.strip()}"): pdtool build puts that prefix into each '
              'build\'s rules.ninja; Visual Studio Installer, Modify, Language packs, English gives English errors')


def cmd_build(a):
    from . import build
    build.build(a.project, a.target, a.release, a.clean, a.define or (), a.jobs, a.keep_going)


def cmd_sim(a):
    from . import sim
    if a.sim_cmd == 'kill':
        print('stopped', sim.kill_all() or 'nothing')
    elif a.sim_cmd == 'data':
        print(sim.data_dir(a.pdx))
    elif a.sim_cmd == 'run':
        from . import logtext, perf
        until = a.until if a.until is not None else (logtext.SCRIPT_END if a.script else None)
        r = sim.run(a.pdx, a.script, a.seconds, until, a.out, a.keep_open, _echo(a), a.file or (), a.others)
        print('---')
        print(_ending(r['log'], r['matched']) if r['matched'] else ('Simulator closed' if r['closed'] else 'time limit'), '|',
              len(r['shots']), 'shots')
        for s in r['shots']:
            print('shot', s)
        for copy, original in r['kept']:
            print('kept', copy, f'(it replaced a file, now {original})' if original else '')
        if 'pdt fps' in r['log'] or 'pdt perf' in r['log']:
            print(perf.summary(r['log']))
        _exit_on_failure(r['log'], until, r['matched'])


def _echo(a):
    """The log lines shown while a game runs: --all every one, --quiet none, otherwise those of pdtools.h and errors."""
    return 'all' if a.all else (None if a.quiet else 'notable')


def _ending(log, matched):
    """How a run that got to its --until line ended: 'failed' when the script failed on the way."""
    from . import logtext
    return 'failed' if logtext.failures(log) else 'matched'


def _exit_on_failure(log, until, matched):
    """Fails the run on a "pdt failed" line (pdt_fail(), a `waitfor` that timed out), and when --until (or a script's
    end) did not come: a crash, the time limit."""
    from . import logtext
    reasons = logtext.failures(log)
    for reason in reasons:
        print('failed:', reason)
    if reasons or (until and not matched):
        sys.exit(1)


def cmd_device(a):
    dev = _device()
    from . import disk, images
    c = a.device_cmd
    if c == 'info':
        for k, v in dev.version_info().items():
            print(f'{k}={v}')
        with dev.Console() as con:
            print(con.command('batpct', 0.5).strip())
    elif c == 'cmd':
        with dev.Console(allow_dangerous=a.dangerous) as con:
            print(con.command(a.command, a.wait))
    elif c == 'screen':
        with dev.Console() as con:
            data = con.screen()
        print('saved', images.save_png(images.from_bits(data), a.out, a.scale))
    elif c == 'keys':
        with dev.Console() as con:
            out = con.press(a.spec, a.delay)
        if out.strip():
            print(out)
    elif c == 'install':
        pdx = Path(a.pdx).resolve()
        with disk.DataDisk() as root:
            copied, unchanged, deleted = disk.copy_changed(pdx, root / a.folder / pdx.name)
            print(f'{pdx.name} -> {a.folder}: copied {copied}, unchanged {unchanged}, deleted {deleted}')
        if a.run:
            with dev.Console() as con:
                con.send('run ' + dev.run_path_for(pdx.name, a.folder))
            print('started', dev.run_path_for(pdx.name, a.folder))
    elif c == 'run':
        _device_run(a, dev)
    elif c == 'launcher':
        with dev.Console() as con:
            con.send('run /System/Launcher.pdx')
    elif c == 'push':
        parts = disk.parts_of(f'Data/{a.bundle}/{a.name or Path(a.file).name}', changeable=True)
        with disk.DataDisk() as root:
            dest = root.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(a.file, dest)
            print('put', dest)
    elif c == 'ls':
        parts = disk.parts_of(a.path)
        with disk.DataDisk() as root:
            folder = root.joinpath(*parts)
            if not folder.is_dir():
                raise SystemExit(f'{a.path}: no such folder on the data disk')
            print('\n'.join(disk.listing(folder, a.recursive)) or '(empty)')
    elif c == 'rm':
        # Every path is checked before the disk is mounted (a reboot into disk mode and back).
        paths = [(p, disk.parts_of(p, changeable=True)) for p in a.paths]
        missing = []
        with disk.DataDisk() as root:
            for p, parts in paths:
                target = root.joinpath(*parts)
                if not target.exists():
                    missing.append(p)
                    continue
                folder = target.is_dir()
                count = disk.remove(target, a.recursive)
                print('deleted', p + (f' ({count} files)' if folder else ''))
        for p in missing:
            print('no such file:', p)
        if missing:
            sys.exit(1)
    elif c == 'mv':
        source, dest = disk.parts_of(a.source, changeable=True), disk.parts_of(a.dest, changeable=True)
        with disk.DataDisk() as root:
            src, dst = root.joinpath(*source), root.joinpath(*dest)
            if not src.exists():
                raise SystemExit(f'no such file: {a.source}')
            if dst.is_dir():
                dst = dst / src.name
            if dst.exists():
                raise SystemExit(f'{a.dest} exists already')
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            print('moved', a.source, '->', dst.relative_to(root).as_posix())
    elif c == 'pull':
        out = Path(a.dest)
        out.mkdir(parents=True, exist_ok=True)
        with disk.DataDisk() as root:
            src = root / 'Data' / a.bundle
            for f in src.rglob('*'):
                if f.is_file():
                    target = out / f.relative_to(src)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, target)
                    print(target)
        for pbm in out.rglob('shot_*.pbm'):
            images.save_png(images.read_pbm(pbm), pbm.with_suffix('.png'))
    elif c == 'crashlog':
        with disk.DataDisk() as root:
            log = root / 'crashlog.txt'
            if log.exists():
                text = log.read_text(encoding='utf-8', errors='replace')
                if a.dest:
                    Path(a.dest).write_text(text, encoding='utf-8')
                print(text[-6000:])
            else:
                print('no crashlog.txt')
    elif c == 'mount':
        print('data disk at', disk.mount())
    elif c == 'eject':
        print('console back on', disk.eject())


def _device_run(a, dev):
    from . import perf
    target = a.target
    if target.endswith('.pdx') and Path(target).exists():
        pdx = Path(target).resolve()
        if a.install:
            from . import disk
            with disk.DataDisk() as root:
                copied, unchanged, deleted = disk.copy_changed(pdx, root / a.folder / pdx.name)
                print(f'{pdx.name} -> {a.folder}: copied {copied}, unchanged {unchanged}, deleted {deleted}')
        target = dev.run_path_for(pdx.name, a.folder)
    script_lines = []
    if a.script:
        script_lines = [l.rstrip('\r\n') for l in Path(a.script).read_text(encoding='utf-8').splitlines()]
        script_lines = [l for l in script_lines if l.strip() and not l.lstrip().startswith('#')]
    from . import logtext
    until = a.until if a.until is not None else (logtext.SCRIPT_END if a.script else None)
    log_path = Path(a.log or 'device.log')
    with dev.Console() as con:
        sent = {'done': not script_lines}

        def on_line(line):
            # pdtools.h prints "pdt ready" once it listens to `msg`: the script goes over then, line by line.
            if not sent['done'] and 'pdt ready' in line:
                for l in script_lines:
                    con.send('msg ' + l)
                    time.sleep(0.02)
                sent['done'] = True

        result = con.capture(log_path, target, a.trace, until, a.seconds, echo=_echo(a), on_line=on_line)
    print('---')
    text = log_path.read_text(encoding='utf-8', errors='replace')
    print(_ending(text, True) if result == 'matched' else result, '| log', log_path.resolve())
    if 'pdt fps' in text or 'pdt perf' in text:
        print(perf.summary(text))
    if a.pull:
        # Screenshots of the script (and anything else the game wrote) are on the device's data disk.
        from . import disk, images
        bundle = config.bundle_id(Path(a.target)) if a.target.endswith('.pdx') and Path(a.target).exists() else a.bundle
        if not bundle:
            raise SystemExit('--pull needs the local .pdx or --bundle')
        out = Path(a.pull)
        out.mkdir(parents=True, exist_ok=True)
        with disk.DataDisk() as root:
            src = root / 'Data' / bundle / 'pdt'
            for f in sorted(src.glob('*')) if src.exists() else []:
                if f.suffix == '.pbm':
                    name = f.stem[5:] if f.stem.startswith('shot_') else f.stem
                    print('shot', images.save_png(images.read_pbm(f), out / (name + '.png')))
                    f.unlink()
                elif f.is_file():
                    shutil.copyfile(f, out / f.name)
    if a.launcher:
        with dev.Console() as con:
            con.send('run /System/Launcher.pdx')
    _exit_on_failure(text, until, result == 'matched')


def cmd_perf(a):
    from . import perf
    print(perf.summary(Path(a.log).read_text(encoding='utf-8', errors='replace')))


def cmd_trace(a):
    from . import trace
    print(trace.analyze(a.log, a.elf, a.segment, a.top, a.base_symbol, a.lines))


def cmd_img(a):
    from . import images
    print('saved', images.save_png(images.read_pbm(a.input), a.output, a.scale))


def cmd_sheet(a):
    from . import images
    print('saved', images.contact_sheet(a.images, a.output, a.columns, a.scale))


def _add_echo_arguments(parser):
    shown = parser.add_mutually_exclusive_group()
    shown.add_argument('--all', action='store_true', help='show every log line while it runs (default: the lines of '
                                                          'pdtools.h but "pdt fps", and errors; the log has them all)')
    shown.add_argument('--quiet', action='store_true', help='show no log lines while it runs')


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    p = argparse.ArgumentParser(prog='pdtool', description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)

    sub.add_parser('doctor', help='check the SDK, compilers, Python modules and the device').set_defaults(func=cmd_doctor)

    b = sub.add_parser('build', help='CMake build for the Simulator and/or the device')
    b.add_argument('project', nargs='?', default='.')
    b.add_argument('--target', '-t', choices=['sim', 'device', 'all'], default='sim')
    b.add_argument('--release', action='store_true', help='Release Simulator build (build/simrel): 20-50x faster than Debug')
    b.add_argument('--clean', action='store_true')
    b.add_argument('-D', dest='define', action='append', help='CMake cache variable NAME=VALUE (reconfigures)')
    b.add_argument('-j', dest='jobs', type=int)
    b.add_argument('-k', '--keep-going', action='store_true', help='compile everything that can be, to see every error')
    b.set_defaults(func=cmd_build)

    s = sub.add_parser('sim', help='Playdate Simulator')
    ssub = s.add_subparsers(dest='sim_cmd', required=True)
    r = ssub.add_parser('run', help='run a .pdx (with a pdtools.h test script); log and screenshots come back')
    r.add_argument('pdx')
    r.add_argument('--script', help='pdtools.h script (see runtime/pdtools.h)')
    r.add_argument('--seconds', type=float, default=60)
    r.add_argument('--until', help='stop when a log line matches (default with --script: "pdt done" or "pdt failed")')
    r.add_argument('--out', help='folder for PNG screenshots and log.txt (default ./pdt-out)')
    r.add_argument('--file', action='append',
                   help="copy this file into the game's Data folder for the run (a file it replaces comes back afterwards)")
    r.add_argument('--keep-open', action='store_true', help='leave the Simulator running (and the --file copies in place)')
    others = r.add_mutually_exclusive_group()
    others.add_argument('--kill', dest='others', action='store_const', const='kill', default='refuse',
                        help='stop the Simulators already running first (without --kill or --beside the run refuses)')
    others.add_argument('--beside', dest='others', action='store_const', const='beside',
                        help='run next to the Simulators already running (two games talking over the network)')
    _add_echo_arguments(r)
    d = ssub.add_parser('data', help="print the game's Simulator Data folder")
    d.add_argument('pdx')
    ssub.add_parser('kill', help='stop every running Simulator')
    s.set_defaults(func=cmd_sim)

    v = sub.add_parser('device', help='Playdate on USB (serial console and data disk)')
    vsub = v.add_subparsers(dest='device_cmd', required=True)
    vsub.add_parser('info', help='firmware, serial number, battery')
    x = vsub.add_parser('cmd', help='send a console command (`help` lists them)')
    x.add_argument('command')
    x.add_argument('--wait', type=float, default=1.5, help='seconds to collect the answer')
    x.add_argument('--dangerous', action='store_true',
                   help='allow the commands that erase, reflash or change the device for good: '
                        'factoryreset, formatdata, fwup, bootdisk, settime, hibernate, esp*')
    x = vsub.add_parser('screen', help='save the screen as PNG')
    x.add_argument('out')
    x.add_argument('--scale', type=int, default=1)
    x = vsub.add_parser('keys', help='press buttons: "a b down a:800 +b -b crank+90 wait wait300"')
    x.add_argument('spec')
    x.add_argument('--delay', type=int, default=250, help='ms between keys')
    x = vsub.add_parser('install', help='copy a .pdx to the device (only changed files)')
    x.add_argument('pdx')
    x.add_argument('--folder', default='Games/User')
    x.add_argument('--run', action='store_true')
    x = vsub.add_parser('run', help='run a game, capture the console (and a pdtools.h script / PC trace)')
    x.add_argument('target', help='local .pdx (installed under --folder) or a device path like Games/User/X.pdx')
    x.add_argument('--install', action='store_true', help='install the local .pdx first')
    x.add_argument('--folder', default='Games/User')
    x.add_argument('--script', help='pdtools.h script, sent with `msg` once the game prints "pdt ready"')
    x.add_argument('--seconds', type=float, default=60)
    x.add_argument('--until', help='stop when a line matches (default with --script: "pdt done" or "pdt failed")')
    x.add_argument('--trace', type=int, default=0, help='firmware PC sampling every N ms (10 recommended)')
    x.add_argument('--log', help='console log file (default device.log)')
    x.add_argument('--launcher', action='store_true', help='go back to the launcher afterwards')
    x.add_argument('--pull', metavar='DIR', help="afterwards copy the game's pdt/ folder here (script screenshots as PNG)")
    x.add_argument('--bundle', help='bundle ID for --pull when TARGET is a device path')
    _add_echo_arguments(x)
    vsub.add_parser('launcher', help='back to the launcher')
    x = vsub.add_parser('push', help="copy a file into a game's Data folder")
    x.add_argument('file')
    x.add_argument('--bundle', required=True)
    x.add_argument('--name')
    x = vsub.add_parser('pull', help="copy a game's Data folder here (screenshots become PNG)")
    x.add_argument('dest')
    x.add_argument('--bundle', required=True)
    x = vsub.add_parser('ls', help='list a folder of the data disk: "" (its root), Data/<bundleID>, Games/User')
    x.add_argument('path', nargs='?', default='')
    x.add_argument('-r', '--recursive', action='store_true')
    x = vsub.add_parser('rm', help='delete files on the data disk (inside Data/, Games/User/, Screenshots/): a save, '
                                   'to start the game afresh')
    x.add_argument('paths', nargs='+', help='paths from the disk\'s root, like Data/<bundleID>/save.json')
    x.add_argument('-r', '--recursive', action='store_true', help='folders too, with what is in them')
    x = vsub.add_parser('mv', help='rename or move a file or folder on the data disk (inside Data/, Games/User/, '
                                   'Screenshots/)')
    x.add_argument('source')
    x.add_argument('dest', help='new path, or a folder to move it into')
    x = vsub.add_parser('crashlog', help='show crashlog.txt from the data disk')
    x.add_argument('dest', nargs='?')
    vsub.add_parser('mount', help='data disk mode (USB drive)')
    vsub.add_parser('eject', help='leave data disk mode')
    v.set_defaults(func=cmd_device)

    x = sub.add_parser('perf', help='frame-time summary of a log with pdt fps/perf lines')
    x.add_argument('log')
    x.set_defaults(func=cmd_perf)

    x = sub.add_parser('trace', help='symbolize a console log captured with --trace')
    x.add_argument('log')
    x.add_argument('elf', help='the device ELF of the same build (build/device/*.elf, unstripped)')
    x.add_argument('--segment', default='all', help='"pdt mark" segment to show')
    x.add_argument('--top', type=int, default=40)
    x.add_argument('--lines', help='list the hot source lines of functions containing this text')
    x.add_argument('--base-symbol', default='pdt_init')
    x.set_defaults(func=cmd_trace)

    x = sub.add_parser('img', help='PBM screenshot to PNG')
    x.add_argument('input')
    x.add_argument('output')
    x.add_argument('--scale', type=int, default=1)
    x.set_defaults(func=cmd_img)

    x = sub.add_parser('sheet', help='contact sheet of screenshots')
    x.add_argument('output')
    x.add_argument('images', nargs='+')
    x.add_argument('--columns', type=int, default=4)
    x.add_argument('--scale', type=int, default=1)
    x.set_defaults(func=cmd_sheet)

    a = p.parse_args(argv)
    try:
        a.func(a)
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as e:
        from . import device
        if isinstance(e, device.DeviceError):
            print('device:', e, file=sys.stderr)
            sys.exit(2)
        raise
