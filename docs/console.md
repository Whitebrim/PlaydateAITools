# The device's serial console

A Playdate on USB is a CDC serial port: VID 0x1331, PID 0x5740, 115200 baud (the rate does not
matter over USB). `pdtool device cmd "<command>"` sends one command and prints the answer;
`pdtool device cmd help` lists them all. A running Playdate Simulator opens this port itself
(to use the device as a controller), so close it first.

## Commands pdtool uses

| Command | Answer / effect |
|---|---|
| `echo off` | no echo of what is typed (pdtool sends it first) |
| `version` | `~version:` then `key=value` lines: target, build, SDK, serial#, pcbver... (`crashed=1` after a crash) |
| `run <path>` | runs a game: data partition paths have no leading slash (`run Games/User/Game.pdx`); system ones do (`run /System/Launcher.pdx`) |
| `screen` | `~screen:` and a newline, then 12,000 bytes: 240 rows of 50 bytes, MSB first, 1 = white |
| `btn +a` / `btn -a` / `btn a` | button down / up / both (a b up down left right menu) |
| `changecrank <deg>` | turns the crank; no `+` sign (the firmware refuses it) |
| `dockcrank`, `enablecrank`, `disablecrank` | crank docking and updates |
| `accel` | simulate an accelerometer change |
| `msg <text>` | calls the game's `setSerialMessageCallback` handler (pdtools.h: a script line) |
| `trace <ms>` / `stoptrace` | prints `~tr: 0x<pc>\t<task>` every N ms, anywhere in the output (in the middle of the game's lines too); the task (gameTask = the game) only when it changes; the game's PCs at their addresses in its ELF, not where it was loaded |
| `stats` | frame time, memory, CPU split (kernel, game, GC, audio...) |
| `memstats` | heap blocks |
| `batpct`, `vbat`, `temp`, `gettime` | battery, voltage, temperature, clock |
| `datadisk` | reboots into USB mass storage (volume PLAYDATE); ejecting reboots back to the launcher |
| `autolock <always\|onBattery>`, `hibernate` | power (`hibernate` puts the device to deep sleep: refused) |
| `luatrace`, `eval` | Lua stack trace, run compiled Lua |
| `stream`, `mute`, `controller`, `bitmap` | Mirror's streaming, controller mode, push a bitmap to the screen |

Never sent by pdtool unless `--dangerous`: `factoryreset`, `formatdata` (erase), `fwup`
(firmware update), `bootdisk` (recovery disk), `settime` (the device's clock), `hibernate` (deep
sleep), `esp*` (Wi-Fi chip flashing and resets).

## The data disk

`datadisk` remounts the device as a USB drive labelled PLAYDATE:

```
Games/            installed games (sideloads under Games/User/)
Data/<bundleID>/  each game's saves and files (what pd->file writes)
crashlog.txt      the last crash
```

The running game ends. pdtool copies only changed files (FAT keeps times to 2 s, so same-size
files are compared by content) and ejects with the Win32 lock/dismount/eject calls — no
Explorer dialog, retried while a virus scanner still holds a file. After the eject the device
reboots to the launcher and the console comes back in a few seconds. `pdtool device ls`, `rm` and
`mv` work on it the same way; they change only what is inside `Data/`, `Games/User/` and
`Screenshots/`.
