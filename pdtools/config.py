"""Where things are: the Playdate SDK, the Simulator, the compilers."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

IS_WIN = sys.platform == 'win32'
IS_MAC = sys.platform == 'darwin'


def sdk_path() -> Path:
    env = os.environ.get('PLAYDATE_SDK_PATH')
    if env:
        return Path(env)
    if IS_WIN:
        return Path(os.environ.get('USERPROFILE', str(Path.home()))) / 'Documents' / 'PlaydateSDK'
    if IS_MAC:
        return Path.home() / 'Developer' / 'PlaydateSDK'
    return Path.home() / 'PlaydateSDK'


def sdk_version() -> str:
    try:
        return (sdk_path() / 'VERSION.txt').read_text().strip()
    except OSError:
        return '?'


def sdk_tool(name: str) -> Path:
    return sdk_path() / 'bin' / (name + '.exe' if IS_WIN else name)


def simulator_exe() -> Path:
    if IS_MAC:
        return sdk_path() / 'bin' / 'Playdate Simulator.app'
    return sdk_tool('PlaydateSimulator')


def sim_data_dir(bundle_id: str) -> Path:
    """The Simulator's Data folder of a game: what pd->file writes and reads first."""
    return sdk_path() / 'Disk' / 'Data' / bundle_id


def read_pdxinfo(pdx: Path) -> dict:
    """Keys of a built .pdx's pdxinfo (bundleID, name, version...)."""
    info = {}
    path = Path(pdx) / 'pdxinfo'
    if not path.exists():
        return info
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            info[key.strip()] = value.strip()
    return info


def bundle_id(pdx: Path) -> str:
    info = read_pdxinfo(pdx)
    if 'bundleID' not in info:
        raise SystemExit(f'{pdx}: no bundleID in pdxinfo')
    return info['bundleID']


def arm_toolchain_bin():
    """Folder of arm-none-eabi-gcc, or None."""
    env = os.environ.get('ARM_TOOLCHAIN')
    candidates = [Path(env)] if env else []
    if IS_WIN:
        tools = Path(os.environ.get('USERPROFILE', str(Path.home()))) / 'tools'
        candidates += sorted(tools.glob('arm-gnu-toolchain-*/bin'), reverse=True)
    for c in candidates:
        if (c / ('arm-none-eabi-gcc.exe' if IS_WIN else 'arm-none-eabi-gcc')).exists():
            return c
    found = shutil.which('arm-none-eabi-gcc')
    return Path(found).parent if found else None


def arm_tool(name: str):
    folder = arm_toolchain_bin()
    if folder is None:
        return None
    return folder / ('arm-none-eabi-' + name + ('.exe' if IS_WIN else ''))


def vs_install():
    """Visual Studio (Build Tools) folder, found with vswhere; Windows only."""
    if not IS_WIN:
        return None
    vswhere = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Microsoft Visual Studio' / 'Installer' / 'vswhere.exe'
    if not vswhere.exists():
        return None
    out = subprocess.run([str(vswhere), '-latest', '-products', '*', '-property', 'installationPath'],
                         capture_output=True, text=True).stdout.strip()
    return Path(out) if out else None


def cmake_exe():
    vs = vs_install()
    if vs:
        exe = vs / 'Common7' / 'IDE' / 'CommonExtensions' / 'Microsoft' / 'CMake' / 'CMake' / 'bin' / 'cmake.exe'
        if exe.exists():
            return exe
    found = shutil.which('cmake')
    return Path(found) if found else None


def ninja_exe():
    vs = vs_install()
    if vs:
        exe = vs / 'Common7' / 'IDE' / 'CommonExtensions' / 'Microsoft' / 'CMake' / 'Ninja' / 'ninja.exe'
        if exe.exists():
            return exe
    found = shutil.which('ninja')
    return Path(found) if found else None


def msvc_env() -> dict:
    """The environment vcvars64.bat sets up (cached per Visual Studio folder and compiler version: it takes
    seconds; an update of Visual Studio moves the compiler to a folder of its new version). VSLANG=1033 asks for
    the compiler's English messages: Visual Studio has them when its English language pack is installed."""
    vs = vs_install()
    if vs is None:
        raise SystemExit('Visual Studio Build Tools not found (needed for Simulator builds on Windows)')
    try:
        tools = (vs / 'VC' / 'Auxiliary' / 'Build' / 'Microsoft.VCToolsVersion.default.txt').read_text().strip()
    except OSError:
        tools = '?'
    key = f'{vs}|{tools}'
    cache = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'pdtools' / 'msvc_env.json'
    env = None
    try:
        data = json.loads(cache.read_text())
        if data.get('vs') == key:
            env = data['env']
    except (OSError, ValueError, KeyError):
        pass
    if env is None:
        vcvars = vs / 'VC' / 'Auxiliary' / 'Build' / 'vcvars64.bat'
        out = subprocess.run(f'cmd /s /c ""{vcvars}" >nul && set"', capture_output=True, text=True, shell=True).stdout
        env = {}
        for line in out.splitlines():
            if '=' in line:
                name, value = line.split('=', 1)
                env[name] = value
        if 'INCLUDE' not in env:
            raise SystemExit(f'{vcvars} did not set up the compiler')
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'vs': key, 'env': env}))
    env = dict(env)
    env['VSLANG'] = '1033'
    return env
