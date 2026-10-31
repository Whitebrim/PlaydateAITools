---
name: playdate
description: Build, run, test and profile Playdate games (C/C++/Lua) in the Playdate Simulator and on a USB-connected Playdate with PlaydateAITools' pdtool — CMake builds for both targets, scripted Simulator runs with screenshots and logs, installing and running on the device, its serial console, screenshots, button presses, frame-time (FPS) measurement and PC-sampling traces. Use for any Playdate development, testing or performance task.
---

# Playdate with pdtool

`pdtool` lives in the PlaydateAITools repository (`python <repo>/pdtool.py ...`, or `pdtool.cmd` /
`pdtool` from that folder). `pdtool doctor` checks the SDK, compilers, Python modules
(`pip install -r requirements.txt`: pyserial, pillow) and the device.

## Rules that save hours

- **Measure speed on the device only.** The Simulator runs the game as a native PC library:
  ~400-3000x faster than the Playdate (a Debug Simulator build is another 20-50x slower than
  Release). A smooth Simulator says nothing about the device. Quote numbers with their build.
- **A running Simulator holds the device's serial port** ("Access denied" on the COM port):
  `pdtool sim kill` before `pdtool device ...`. `pdtool sim run` stops the Simulator it started.
- **Never send** `factoryreset`, `formatdata`, `fwup`, `bootdisk` or `esp*` to the console;
  pdtool refuses them unless `--dangerous`.
- The Simulator prints nothing to stdout: a game logs through `runtime/pdtools.h` into
  `Data/<bundleID>/pdt/log.txt`; on the device the same lines come over the serial port.
- Device file writes of ~2 KB+ from a coroutine's own stack failed with "I/O error" (HoMM2
  port): write files from the update callback's stack.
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
`snprintf`, `atof` or `abort` pull in.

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
quit               # "pdt done"
```

```
pdtool sim run build/Game.pdx --script test.txt --out shots/   # log + PNGs; stops at "pdt done"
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
pdtool device launcher
```

`device run --script` sends the script line by line with the console's `msg` once the game
prints "pdt ready"; scripted runs on both targets are frame-exact. Console paths on the data
partition take no leading slash (`run Games/User/Game.pdx`); the launcher is
`/System/Launcher.pdx`.

## Performance work

- `pdt fps` lines come every second, `pdt perf` per `mark` segment: frames, fps, avg/p50/p95/max
  ms, plus `pdt_section_begin/end` timings. `pdtool perf run.log` tabulates them.
- `--trace 10` samples the program counter every 10 ms ("trace 5" once crashed the firmware);
  `pdtool trace` maps the game's addresses through the ELF (pdtools.h logs `pdt base`, the
  address of `pdt_init`) and the firmware's through the SDK's symbols.db.
- Device facts in `docs/hardware.md`: Rev A has 4 KB I- and D-cache; external RAM random reads
  cost ~1.5 us; the FPU is single precision (double math is software, ~12x slower); a clock
  read costs ~15 us; code layout moves timings (keep hot loops small and together).
