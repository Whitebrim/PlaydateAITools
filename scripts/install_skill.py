"""Links skills/playdate into ~/.claude/skills/playdate so every Claude Code session finds it.

A directory junction on Windows (no admin rights needed), a symlink elsewhere: the skill follows
this repository as it changes. `--copy` copies instead; `--remove` takes it away.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / 'skills' / 'playdate'
TARGET = Path.home() / '.claude' / 'skills' / 'playdate'


def remove():
    if TARGET.is_symlink() or (TARGET.exists() and os.path.realpath(TARGET) != str(TARGET)):
        os.rmdir(TARGET) if sys.platform == 'win32' else TARGET.unlink()
    elif TARGET.exists():
        shutil.rmtree(TARGET)


def main():
    if '--remove' in sys.argv:
        remove()
        print('removed', TARGET)
        return
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if TARGET.exists() or TARGET.is_symlink():
        remove()
    if '--copy' in sys.argv:
        shutil.copytree(SOURCE, TARGET)
    elif sys.platform == 'win32':
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(TARGET), str(SOURCE)], check=True, capture_output=True)
    else:
        TARGET.symlink_to(SOURCE, target_is_directory=True)
    print(TARGET, '->', SOURCE)
    print('pdtool:', Path(__file__).resolve().parent.parent / 'pdtool.py')


if __name__ == '__main__':
    main()
