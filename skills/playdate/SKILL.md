---
name: playdate
description: Build, run, test and profile Playdate games with PlaydateAITools' pdtool — CMake builds of C/C++ games for the Simulator and the device, scripted tests (runtime/pdtools.h) that pass or fail with screenshots, logs and frame times (FPS), installing and running any game (Lua too) on a USB-connected Playdate, its serial console, screenshots, button presses, data disk files and PC-sampling traces. Use for any Playdate development, testing or performance task.
---

# Playdate with pdtool

`pdtool` lives in the PlaydateAITools repository (`python <repo>/pdtool.py ...`, `pdtool.cmd` /
`pdtool` from that folder, or `pdtool` on the PATH after `pip install -e <repo>`). `pdtool doctor`
checks the SDK, compilers, Python modules (`pip install -r requirements.txt`: pyserial, pillow)
and the device. The test scripts and frame times need a C/C++ game built with `runtime/pdtools.h`;
the device commands (install, run, screen, keys, cmd, ls/rm/mv) work for any game, Lua too.

## Rules that save hours

- **Measure speed on the device only.** The Simulator runs the game as a native PC library:
  ~400-3000x faster than the Playdate (a Debug Simulator build is another 20-50x slower than
  Release). A smooth Simulator says nothing about the device. Quote numbers with their build.
- **A running Simulator holds the device's serial port** ("Access denied" on the COM port):
  `pdtool sim kill` before `pdtool device ...`. `pdtool sim run` stops the Simulator it started,
  and refuses to start beside one already running unless `--kill` (stop it) or `--beside`.
- **Never send** `factoryreset`, `formatdata`, `fwup`, `bootdisk`, `settime`, `hibernate` or
  `esp*` to the console; pdtool refuses them unless `--dangerous`.
- **The exit code is the verdict**: `sim run` / `device run` with a script exit with 1 when the
  log has "pdt failed" (`pdt_fail()`, a `waitfor` that timed out) or the script never got to its
  end (a crash, the time limit). Read the "failed:" lines.
- The Simulator prints nothing to stdout: a game logs through `runtime/pdtools.h` into
  `Data/<bundleID>/pdt/log.txt`; on the device the same lines come over the serial port. While a
  test runs pdtool shows the lines of pdtools.h (not "pdt fps") and error-looking ones; `--all`
  shows every line, the saved log has them all.
- Device file writes of ~2 KB+ from a coroutine's own stack failed with "I/O error" (HoMM2
  port): write files from the update callback's stack. For the same reason call
  `pdt_begin_frame()` / `pdt_end_frame()` there, not in a coroutine: a `shot` writes 12 KB.
- A game may call `resetElapsedTime()` itself: pdtools.h keeps its own time right (frame times,
  `wait 2s`) by the millisecond clock.
- Entering the data disk (`install`, `push`, `pull`) reboots the device out of the running game:
  capture logs first.
- Do the device's work yourself (install, run, read the log, take screenshots); ask the user
  only for things that need hands (unplugged device, crash screen, physical checks).

## Build

```
pdtool build <project> --target all     # device (build/device) then Simulator (build/sim): one .pdx with both
pdtool build <project> --release        # Release Simulator build (build/simrel)
```

Projects use the SDK's CMake support (`include(${SDK}/C_API/buildsupport/playdate_game.cmake)`);
give the device and Simulator targets the same name so both binaries land in one .pdx. Device
builds link newlib: `pdtools.h` supplies weak stubs for `_close`, `_write`, `_exit`... which
`snprintf`, `atof` or `abort` pull in. With a Visual Studio in another language than English
CMake may record ninja's header-dependency prefix wrongly (then a changed header rebuilds
nothing, and old objects link against new declarations): `pdtool build` writes the compiler's
real prefix into `rules.ninja` ("pdtool: the compiler starts its include lines otherwise...");
`pdtool doctor` shows the compiler's language. A build folder made with plain `cmake` lacks this.

## Test in the Simulator

Put `runtime/pdtools.h` in the game (one .c with `#define PDTOOLS_IMPLEMENTATION`), call
`pdt_init(pd)` at kEventInit, `pdt_begin_frame()` / `pdt_end_frame()` around each update and
read input with `pdt_buttons()`, `pdt_crank_change()`, `pdt_crank_angle()`,
`pdt_crank_docked()`, `pdt_accelerometer()`. Then a script plays the input:

```
wait 30            # frames ("wait 2s" = seconds)
press a            # also: hold right 20, down b / up b, crank 90, crankto 180, dock, undock
accel 0 0.7 0.7    # accelerometer override ("accel off")
shot title         # screenshot -> PNG (one per frame)
mark gameplay      # perf segment: "pdt perf gameplay frames .. fps .. avg/p50/p95/max ms"
call level 5       # game-specific command (pdt_set_command_handler)
waitfor 30s level 5 ready   # until the game logs a line with that text; "pdt failed" after 30 s
quit               # "pdt done"
```

Prefer `waitfor` to a guessed `wait` wherever the game takes its own time (loading, generating,
the AI's turn): the game logs `pdt_log("level %d ready", n)` when it is. A leading number is the
limit (`waitfor 120 ...` frames, `waitfor 30s ...`); without one it waits for ever. The game's own
checks fail a test with `pdt_fail("reason")` (from a `call` handler, say).

```
pdtool sim run build/Game.pdx --script test.txt --out shots/   # log + PNGs; stops at "pdt done"/"pdt failed"
pdtool sim run build/Game.pdx --script t.txt --file save.json  # with a save in the Data folder (put back after)
pdtool sheet sheet.png shots/*.png                            # look at many screenshots at once
```

Read the PNGs (Read tool) to check the screens; judge 1-bit art at 1x, the device's scale.

## On the device (USB)

```
pdtool device info                                   # firmware, serial number, battery
pdtool device install build/Game.pdx --run           # data disk -> Games/User/Game.pdx (changed files only)
pdtool device run build/Game.pdx --install --script test.txt --log run.log --pull shots/
pdtool device run Games/User/Game.pdx --seconds 30 --trace 10 --log t.log   # PC sampler
pdtool trace t.log build/device/Game.elf --top 40    # where the time went (needs the unstripped ELF of that build)
pdtool device screen now.png                         # the screen right now
pdtool device keys "a down down a:800 crank+90 wait"
pdtool device cmd "stats"                            # any console command; `help` lists them
pdtool device crashlog                               # after "crashed=1" in `version` or a crash screen
pdtool device ls Data/com.example.game               # the game's saves (-r: and below)
pdtool device rm Data/com.example.game/save.json     # start afresh (only inside Data/, Games/User/, Screenshots/)
pdtool device mv Data/com.example.game/a.json Data/com.example.game/b.json
pdtool device launcher
```

Each data disk command (install, push, pull, ls, rm, mv) reboots into disk mode and back, ~10 s:
give `rm` all its paths at once.

`device run --script` sends the script line by line with the console's `msg` once the game
prints "pdt ready"; scripted runs on both targets are frame-exact. Console paths on the data
partition take no leading slash (`run Games/User/Game.pdx`); the launcher is
`/System/Launcher.pdx`.

## Performance work

- `pdt fps` lines come every second, `pdt perf` per `mark` segment: frames, fps, avg/p50/p95/max
  ms, plus `pdt_section_begin/end` timings. `pdtool perf run.log` tabulates them.
- `--trace 10` samples the program counter every 10 ms ("trace 5" once crashed the firmware);
  `pdtool trace` maps the game's samples (they come at the ELF's own addresses) to its functions
  and the firmware's through the SDK's symbols.db; `--lines NAME` lists a function's hot lines.
  Samples of the game's calls into the system (drawing, files) are the firmware's, in gameTask.
- Device facts in `docs/hardware.md`: Rev A has 4 KB I- and D-cache; external RAM random reads
  cost ~1.5 us; the FPU is single precision (double math is software, ~12x slower); a clock
  read costs ~15 us; code layout moves timings (keep hot loops small and together).
