"""The Playdate's data disk: the console's `datadisk` reboots it into USB mass storage
(volume PLAYDATE: Games/, Data/<bundleID>/, crashlog.txt...); ejecting it reboots the
device back to the launcher and the serial console comes back."""
import ctypes
import hashlib
import os
import shutil
import string
import subprocess
import time
from pathlib import Path

from . import device
from .config import IS_MAC, IS_WIN

LABEL = 'PLAYDATE'


def find_drive():
    """Root of the mounted data disk, or None."""
    if IS_WIN:
        kernel32 = ctypes.windll.kernel32
        mask = kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if not mask & (1 << i):
                continue
            root = f'{letter}:\\'
            name = ctypes.create_unicode_buffer(261)
            if kernel32.GetVolumeInformationW(root, name, 261, None, None, None, None, 0) and name.value == LABEL:
                return Path(root)
        return None
    if IS_MAC:
        p = Path('/Volumes') / LABEL
        return p if p.exists() else None
    try:
        for line in Path('/proc/mounts').read_text().splitlines():
            parts = line.split()
            if len(parts) > 1 and Path(parts[1]).name == LABEL:
                return Path(parts[1].replace('\\040', ' '))
    except OSError:
        pass
    return None


def mount(timeout=60.0) -> Path:
    drive = find_drive()
    if drive:
        return drive
    with device.Console() as c:
        c.send('datadisk')
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.5)
        drive = find_drive()
        if drive and (drive / 'Games').exists():
            return drive
    raise device.DeviceError('the data disk did not appear (is the device unlocked?)')


def _eject_windows(drive: Path) -> str:
    """Locks, dismounts and ejects the volume without the Explorer dialog: 'ok' or the failing step."""
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW('\\\\.\\' + str(drive)[0] + ':', 0xC0000000, 3, None, 3, 0, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return f'open {ctypes.GetLastError()}'
    try:
        returned = ctypes.c_ulong(0)
        io = kernel32.DeviceIoControl
        io.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                       ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
        if not io(handle, 0x00090018, None, 0, None, 0, ctypes.byref(returned), None):   # FSCTL_LOCK_VOLUME
            return f'lock {ctypes.GetLastError()}'
        if not io(handle, 0x00090020, None, 0, None, 0, ctypes.byref(returned), None):   # FSCTL_DISMOUNT_VOLUME
            return f'dismount {ctypes.GetLastError()}'
        allow = ctypes.c_ubyte(0)
        io(handle, 0x002D4804, ctypes.byref(allow), 1, None, 0, ctypes.byref(returned), None)  # IOCTL_STORAGE_MEDIA_REMOVAL
        if not io(handle, 0x002D4808, None, 0, None, 0, ctypes.byref(returned), None):   # IOCTL_STORAGE_EJECT_MEDIA
            return f'eject {ctypes.GetLastError()}'
        return 'ok'
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def eject(timeout=90.0):
    """Ejects the data disk and waits for the serial console to come back."""
    drive = find_drive()
    if drive is None:
        return device.wait_port(60)
    deadline = time.time() + timeout
    result = ''
    while time.time() < deadline and find_drive() is not None:
        if IS_WIN:
            # A virus scanner still reading the files just copied makes the lock fail for a moment.
            result = _eject_windows(drive)
        elif IS_MAC:
            result = 'ok' if subprocess.run(['diskutil', 'eject', str(drive)]).returncode == 0 else 'diskutil'
        else:
            result = 'ok' if subprocess.run(['umount', str(drive)]).returncode == 0 else 'umount'
        if result == 'ok':
            break
        time.sleep(2)
    if result != 'ok' and find_drive() is not None:
        raise device.DeviceError(f'the data disk is still mounted ({result})')
    return device.wait_port(60)


def _same(a: Path, b: Path) -> bool:
    sa, sb = a.stat(), b.stat()
    if sa.st_size != sb.st_size:
        return False
    # FAT keeps times to 2 s; pdc rewrites every file on each build, so equal sizes get their content compared.
    if abs(sa.st_mtime - sb.st_mtime) < 3:
        return True
    return _md5(a) == _md5(b)


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


# The Simulator's build of the game inside a .pdx: of no use on the device, and often the biggest file.
SIMULATOR_BINARIES = {'pdex.dll', 'pdex.dylib', 'pdex.so'}


def copy_changed(source: Path, destination: Path, delete_extra=True, skip=SIMULATOR_BINARIES):
    """Mirrors a folder (a .pdx) onto the disk, copying only what changed. Returns (copied, unchanged, deleted)."""
    copied = unchanged = deleted = 0
    destination.mkdir(parents=True, exist_ok=True)
    wanted = set()
    for src in source.rglob('*'):
        if not src.is_file() or src.name in skip:
            continue
        rel = src.relative_to(source)
        wanted.add(rel.as_posix().lower())
        dst = destination / rel
        if dst.exists() and _same(src, dst):
            unchanged += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        st = src.stat()
        os.utime(dst, (st.st_atime, st.st_mtime))
        copied += 1
    if delete_extra:
        for dst in sorted(destination.rglob('*'), reverse=True):
            rel = dst.relative_to(destination).as_posix().lower()
            if dst.is_file() and rel not in wanted:
                dst.unlink()
                deleted += 1
            elif dst.is_dir() and not any(dst.iterdir()):
                dst.rmdir()
    return copied, unchanged, deleted


# What pdtool may delete, move or write on the data disk: what is inside these folders, not the folders themselves
# (Games/Purchased, System/... and the disk's root stay as they are).
CHANGEABLE = (('Data',), ('Games', 'User'), ('Screenshots',))


def parts_of(path: str, changeable=False) -> list:
    """The folders and name of a path on the data disk ("Data/com.example.game/save.json"; "" is the root).
    changeable: the path must be inside one of CHANGEABLE (raises DeviceError otherwise)."""
    parts = [p for p in path.replace('\\', '/').split('/') if p not in ('', '.')]
    if any(p == '..' or ':' in p for p in parts) or path.startswith(('/', '\\')):
        raise device.DeviceError(f'{path}: give a path on the data disk relative to its root, like Data/<bundleID>/file')
    if changeable:
        lower = [p.lower() for p in parts]
        if not any(len(lower) > len(top) and lower[:len(top)] == [t.lower() for t in top] for top in CHANGEABLE):
            raise device.DeviceError(f'{path}: pdtool changes only what is inside ' +
                                     ', '.join('/'.join(top) + '/' for top in CHANGEABLE))
    return parts


def listing(folder: Path, recursive=False) -> list:
    """Lines "size  path" (folders end in '/') of what is in a folder of the data disk."""
    lines = []
    for p in sorted(folder.rglob('*') if recursive else folder.iterdir(), key=lambda p: p.as_posix().lower()):
        rel = p.relative_to(folder).as_posix()
        lines.append(f'{"":>10}  {rel}/' if p.is_dir() else f'{p.stat().st_size:>10}  {rel}')
    return lines


def remove(target: Path, recursive=False) -> int:
    """Deletes a file, or a folder with what is in it when recursive. Returns the number of files deleted."""
    if target.is_dir():
        if not recursive:
            raise device.DeviceError(f'{target} is a folder: pass -r to delete it with what is in it')
        count = sum(1 for p in target.rglob('*') if p.is_file())
        shutil.rmtree(target)
        return count
    target.unlink()
    return 1


class DataDisk:
    """`with DataDisk() as root:` mounts the data disk, ejects it afterwards (even on errors)."""

    def __enter__(self) -> Path:
        self.root = mount()
        return self.root

    def __exit__(self, *exc):
        eject()
