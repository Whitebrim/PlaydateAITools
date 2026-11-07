"""CMake builds of a Playdate C/C++ project: the Simulator library (MSVC on Windows) and the
device binary (Arm GNU toolchain), with the SDK's own CMake support (playdate_game.cmake).

Build folders: build/sim (Debug), build/simrel (Release), build/device (Release).
For one .pdx with both binaries build the device first, then the Simulator: pdc packs
whatever pdex.elf / pdex.dll sits in Source/ at the time.

Ninja learns which headers an MSVC object depends on from the compiler's /showIncludes lines,
which start with a prefix in the compiler's language ("Note: including file:"). CMake writes the
prefix it found into rules.ninja, but in another language it may find it wrong (a Russian
Visual Studio printed its letters into CMake as '?' and into ninja as themselves): ninja then
records no headers, and a header's change rebuilds nothing. pdtool asks the compiler for the
prefix the way ninja runs it and puts that into rules.ninja before each Simulator build.
"""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import config

DEPS_PREFIX_KEY = b'msvc_deps_prefix = '


def _run(cmd, env, cwd):
    print('>', ' '.join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], env=env, cwd=cwd)
    if r.returncode != 0:
        raise SystemExit(f'build failed ({r.returncode})')


def showincludes_prefix(env):
    """The bytes this compiler writes before the path on each /showIncludes line when it runs as ninja runs it (a
    child of this process, its output in a pipe): b"Note: including file: " in English. None without a compiler."""
    cl = shutil.which('cl', path=env.get('PATH') or env.get('Path'))
    if cl is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / 'pdtprobe.h').write_text('int pdt_probe;\n')
        (folder / 'pdtprobe.c').write_text('#include "pdtprobe.h"\n')
        out = subprocess.run([cl, '/nologo', '/showIncludes', '/c', 'pdtprobe.c', '/Fopdtprobe.obj'], cwd=folder, env=env,
                             capture_output=True).stdout
    for line in out.splitlines():
        if line.rstrip().lower().endswith(b'pdtprobe.h'):
            # The path is absolute: the prefix ends where its drive starts.
            m = re.search(rb'[A-Za-z]:\\', line)
            if m:
                return line[:m.start()].rstrip(b' ') + b' '
    return None


def deps_prefix_of(folder: Path):
    """The msvc_deps_prefix of a build folder's rules.ninja (None without one)."""
    rules = folder / 'CMakeFiles' / 'rules.ninja'
    if not rules.exists():
        return None
    for line in rules.read_bytes().splitlines():
        if line.startswith(DEPS_PREFIX_KEY):
            return line[len(DEPS_PREFIX_KEY):]
    return None


def fix_deps_prefix(folder: Path, prefix: bytes) -> bool:
    """Puts the compiler's real /showIncludes prefix into the folder's rules.ninja. True if it was another one."""
    rules = folder / 'CMakeFiles' / 'rules.ninja'
    if prefix is None or not rules.exists():
        return False
    data = rules.read_bytes()
    lines = data.split(b'\n')
    changed = False
    for i, line in enumerate(lines):
        if line.rstrip(b'\r').startswith(DEPS_PREFIX_KEY):
            ending = b'\r' if line.endswith(b'\r') else b''
            fixed = DEPS_PREFIX_KEY + prefix + ending
            if line != fixed:
                lines[i] = fixed
                changed = True
    if changed:
        rules.write_bytes(b'\n'.join(lines))
    return changed


def build(project, target='sim', release=False, clean=False, defines=(), jobs=None, keep_going=False):
    project = Path(project).resolve()
    if not (project / 'CMakeLists.txt').exists():
        raise SystemExit(f'{project}: no CMakeLists.txt')
    targets = ['device', 'sim'] if target == 'all' else [target]
    for t in targets:
        _build_one(project, t, release, clean, defines, jobs, keep_going)


def _build_one(project, target, release, clean, defines, jobs, keep_going=False):
    cmake, ninja = config.cmake_exe(), config.ninja_exe()
    if cmake is None or ninja is None:
        raise SystemExit('CMake and Ninja are needed (Visual Studio Build Tools has both on Windows)')
    env = dict(os.environ)
    env.setdefault('PLAYDATE_SDK_PATH', str(config.sdk_path()))
    args = ['-G', 'Ninja', f'-DCMAKE_MAKE_PROGRAM={ninja}']
    if target == 'device':
        arm = config.arm_toolchain_bin()
        if arm is None:
            raise SystemExit('arm-none-eabi-gcc not found (set ARM_TOOLCHAIN to its bin folder)')
        env['PATH'] = str(arm) + os.pathsep + env['PATH']
        folder = project / 'build' / 'device'
        toolchain = config.sdk_path() / 'C_API' / 'buildsupport' / 'arm.cmake'
        args += ['-DCMAKE_BUILD_TYPE=Release', f'-DCMAKE_TOOLCHAIN_FILE={toolchain}']
    else:
        if config.IS_WIN:
            env.update(config.msvc_env())
            env['PLAYDATE_SDK_PATH'] = str(config.sdk_path())
        folder = project / 'build' / ('simrel' if release else 'sim')
        args += [f'-DCMAKE_BUILD_TYPE={"Release" if release else "Debug"}']
    args += [f'-D{d}' for d in defines]
    if clean and folder.exists():
        shutil.rmtree(folder)
    if not (folder / 'build.ninja').exists() or defines:
        _run([cmake, '-S', project, '-B', folder] + args, env, project)
    if target != 'device' and config.IS_WIN:
        # CMake rewrites rules.ninja when it reconfigures, a changed CMakeLists.txt within a build too: that
        # happens first (the build.ninja target), then the prefix goes in, then the build.
        _run([cmake, '--build', folder, '--target', 'build.ninja'], env, project)
        if fix_deps_prefix(folder, showincludes_prefix(env)):
            print('pdtool: the compiler starts its include lines otherwise than rules.ninja had it (another language or '
                  f'code page): {folder.name}/CMakeFiles/rules.ninja has the real prefix now, so a header\'s change '
                  'rebuilds what includes it', flush=True)
    build_cmd = [cmake, '--build', folder]
    if jobs:
        build_cmd += ['-j', str(jobs)]
    if keep_going:
        build_cmd += ['--', '-k', '0']
    _run(build_cmd, env, project)
