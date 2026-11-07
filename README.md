# PlaydateAITools

Tools for building, testing and profiling [Playdate](https://play.date) games in the Simulator
and on a USB-connected Playdate — made so that Claude (or a person) can do the whole loop from a
terminal: build, run a scripted test, read the log and the screenshots, install on the device,
measure frames per second there, find where the time goes.

- `pdtool` — one command-line tool (Python 3, Windows first; macOS/Linux paths included)
- `runtime/pdtools.h` — a single-header C helper a game includes: test scripts that play input
  frame by frame, screenshots, frame-time reports, logs the Simulator otherwise can't give
- `skills/playdate/SKILL.md` — a Claude Code skill that teaches the workflow and its pitfalls
- `docs/` — the device's console, the Simulator's quirks, measured hardware costs

## Setup

```
python -m pip install -r requirements.txt     # pyserial, pillow
python pdtool.py doctor                       # SDK, CMake/Ninja, MSVC, arm-none-eabi-gcc, device
python scripts/install_skill.py               # link the skill into ~/.claude/skills/playdate
```

`python -m pip install -e .` instead puts a `pdtool` command on the PATH (the same code, from this
folder). The SDK is found through `PLAYDATE_SDK_PATH` (default `%USERPROFILE%\Documents\PlaydateSDK`), the
Arm toolchain through `ARM_TOOLCHAIN` or `%USERPROFILE%\tools\arm-gnu-toolchain-*\bin`, CMake,
Ninja and MSVC through Visual Studio (Build Tools). A Visual Studio in another language than
English works too: ninja finds the headers each file includes by the compiler's
"Note: including file:" lines, which CMake can record wrongly in another language (a header's change
then rebuilds nothing); `pdtool build` puts the compiler's own wording into `rules.ninja`.

## Commands

| Command | Does |
|---|---|
| `pdtool doctor` | checks everything above and the device |
| `pdtool build [dir] -t sim\|device\|all [--release] [-k]` | CMake + Ninja builds into `build/sim`, `build/simrel`, `build/device` (`-k`: keep going past errors) |
| `pdtool sim run X.pdx --script s.txt --out dir [--file save.json]` | runs a scripted test in the Simulator until "pdt done" or "pdt failed"; saves the log, PNG screenshots and a frame-time table; exit code 1 when the test failed |
| `pdtool sim kill` / `sim data X.pdx` | stop Simulators / print the game's Data folder |
| `pdtool device info` | firmware, serial number, battery |
| `pdtool device install X.pdx [--run]` | copies changed files to `Games/User` through the data disk |
| `pdtool device run X.pdx [--install] [--script s.txt] [--trace 10] [--pull dir]` | runs the game, captures the console until "pdt done" or "pdt failed", frame-time table, screenshots back; exit code 1 when the test failed |
| `pdtool device screen out.png` | the screen now |
| `pdtool device keys "a down a:800 crank+90 wait"` | presses buttons, turns the crank |
| `pdtool device cmd "stats"` | any console command (`help` lists them; destructive ones are refused) |
| `pdtool device push/pull/crashlog/launcher/mount/eject` | Data folder files, crash log, launcher, data disk |
| `pdtool device ls Data/<bundleID>`, `rm`, `mv` | list, delete (a save, to start afresh) and rename files on the data disk; changes only inside `Data/`, `Games/User/`, `Screenshots/` |
| `pdtool perf run.log` | frame-time table of a log |
| `pdtool trace run.log build/device/X.elf` | where the device's time went (firmware PC sampler + ELF) |
| `pdtool img a.pbm a.png`, `pdtool sheet out.png *.png` | screenshot conversion, contact sheets |

## In the game

```c
#define PDTOOLS_IMPLEMENTATION   // in one .c file
#include "pdtools.h"

static int update(void* ud)
{
    pdt_begin_frame();
    PDButtons cur, pushed;
    pdt_buttons(&cur, &pushed, NULL);        // instead of pd->system->getButtonState
    float turn = pdt_crank_change();          // pdt_crank_angle(), pdt_crank_docked(), pdt_accelerometer()
    int s = pdt_section_begin("physics");     // optional timing of parts of the frame
    /* ... */
    pdt_section_end(s);
    /* draw */
    pdt_end_frame();
    return 1;
}
// kEventInit: pdt_init(pd);  optional pdt_set_command_handler(fn, ud) for `call ...` lines
```

A test script, one command per line (`#` comments; `N` frames or `Ns` seconds):

```
wait 30
press a
hold right 20
crank 90            # also crankto A, dock, undock
accel 0 0.7 0.7     # accelerometer override; "accel off"
shot menu           # screenshot of this frame
mark level1         # measured segment -> "pdt perf level1 frames .. fps .. avg p50 p95 max"
call warp 5         # handed to the game
waitfor 30s level 5 ready   # until the game logs a line with that text; fails the test after 30 s
quit                # "pdt done"
```

`waitfor` replaces a guessed `wait` where the game takes its own time (loading, generating a map):
the game says it is ready with `pdt_log("level %d ready", n)`. A game's own checks fail the test with
`pdt_fail("reason")`: the log gets "pdt failed reason", the script stops and `pdtool` exits with 1.

In the Simulator the script is `Data/<bundleID>/pdt/script.txt`; on the device `pdtool device run
--script` sends the lines with the console's `msg` as soon as the game prints "pdt ready". The
same script gives the same frames on both. While a test runs pdtool shows the lines of pdtools.h
(but the once-a-second "pdt fps") and those that look like errors; `--all` shows every line,
`--quiet` none, the log file has them all. Device builds also get weak newlib stubs (`_write`,
`_exit`...) that `snprintf`, `atof` or `abort` need. In the Windows Simulator a crash of the game is
logged as "pdt crash" lines with the call stack (function, file, line) before the Simulator
closes, and `pdt_symbol(address)` names any code or data address.

`sim run` refuses to start while another Simulator runs (one running the same game shares its Data
folder): `--kill` stops it first, `--beside` runs next to it. `--file` puts a file into the game's
Data folder for the run and takes it away afterwards, putting back what it replaced.

`examples/selftest` is a small game that exercises all of it (and `call membench` measures the
device's memories and instruction cache, see `docs/hardware.md`):

```
python pdtool.py build examples/selftest -t all
python pdtool.py sim run examples/selftest/build/PdtSelftest.pdx --script examples/selftest/test.txt
python pdtool.py device run examples/selftest/build/PdtSelftest.pdx --install --script examples/selftest/test.txt --pull shots
```

pdtool's own tests (no device, no SDK needed):

```
python -m unittest discover -s tests
```

## Layout

```
pdtool.py, pdtool.cmd, pdtool   entry points (pyproject.toml: `pip install -e .`)
pdtools/        cli, config (paths), device (serial console), disk (data disk), sim, build,
                images, perf, trace, logtext (log lines)
runtime/        pdtools.h
skills/playdate Claude Code skill
docs/           console.md, simulator.md, hardware.md
examples/       selftest
scripts/        install_skill.py
tests/          unit tests of pdtools/
```
