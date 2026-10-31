"""CMake builds of a Playdate C/C++ project: the Simulator library (MSVC on Windows) and the
device binary (Arm GNU toolchain), with the SDK's own CMake support (playdate_game.cmake).

Build folders: build/sim (Debug), build/simrel (Release), build/device (Release).
For one .pdx with both binaries build the device first, then the Simulator: pdc packs
whatever pdex.elf / pdex.dll sits in Source/ at the time.
"""
import os
import shutil
import subprocess
from pathlib import Path

from . import config


def _run(cmd, env, cwd):
    print('>', ' '.join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], env=env, cwd=cwd)
    if r.returncode != 0:
        raise SystemExit(f'build failed ({r.returncode})')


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
    build_cmd = [cmake, '--build', folder]
    if jobs:
        build_cmd += ['-j', str(jobs)]
    if keep_going:
        build_cmd += ['--', '-k', '0']
    _run(build_cmd, env, project)
