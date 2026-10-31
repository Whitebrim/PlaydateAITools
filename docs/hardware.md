# Playdate hardware and measured speeds

What the device is, and what things cost on it. Measured numbers name where they come from;
re-measure on the device before relying on one for a decision.

## The two revisions

| | Rev A (sold until 2023) | Rev B |
|---|---|---|
| MCU | STM32F746, Cortex-M7 @ 180 MHz | STM32H7B0, Cortex-M7 @ 180 MHz |
| L1 caches | 4 KB I + 4 KB D | 16 KB I + 16 KB D |
| Internal SRAM | 320 KB | ~1.4 MB |
| External RAM | 16 MB | 16 MB |

(Playdate community wiki, Hardware page.) Rev B is faster when the working set fits the cache
or access is sequential; Rev A is faster with scattered accesses that miss anyway. Profile on
the revision you ship for; the console's `version` prints `target=dvt1`, `pcbver=0x01` on the
Rev A used for the numbers below.

- FPU: single precision only (`-mfpu=fpv5-sp-d16`): every `double` operation is a software
  routine. Write `1.0f`, use `sinf`/`sqrtf`, compile with `-Wdouble-promotion` (the SDK does).
- Game binary, heap and stack live in the external RAM. The SDK's device build gives the game's
  own `malloc` (newlib, via `setup.c`) an 8 MB heap and a 61,800-byte stack
  (`C_API/buildsupport/playdate.cmake`); `pd->system->realloc` uses the system's heap.
  The console's `stats` shows `mem total` ~16.4 MB.
- Display: 400x240 1-bit Sharp memory LCD, 50 Hz at most (`setRefreshRate(50)`), no backlight.
  The frame buffer is 52 bytes per row (`LCD_ROWSIZE`), 1 = white.
- Input: d-pad, A, B, crank (absolute angle + change, docked state), 3-axis accelerometer
  (no gyroscope: tilt only, rotation around the vertical axis is invisible to it). Menu and lock
  buttons belong to the system.

## Costs measured on a Rev A

From the HoMM2 port (fheroes2 on the Playdate, 2026-10, firmware 3.1.x):

| What | Cost |
|---|---|
| Reading the clock (`getElapsedTime` etc.) | ~14-16 us |
| Random read from external RAM (cache miss) | ~1.5 us |
| `double` arithmetic (software) vs `float` | ~670 ns vs ~55 ns per operation |
| System `malloc` vs a simple pool | ~71 us vs ~9 us |
| I-cache line miss (code in external RAM) | ~2 us |
| `-Os` vs `-O2` (same game) | `-Os` 19% slower: keep `-O2` |

From the selftest example of this repository (`examples/selftest`):

| What | Device | Debug Simulator |
|---|---|---|
| 40,000 `sinf` calls in a loop | 51 ms | 0.13 ms (~390x) |
| clear + one line + one ellipse + one line of text | 1.3 ms | 0.01 ms |

Lessons from those ports:

- Code layout matters: with 4 KB of I-cache a change can slow unrelated code. Keep a hot loop and
  what it calls small and together (HoMM2 put its per-node pathfinder code in one section linked
  first, -16%).
- The Cortex-M7 DWT cycle counter is not usable from a game (reserved; touching it crashed).
- A frame that waits in `yield` is not idle time by itself: measure (sampler, `pdt_section_*`)
  before predicting a gain.
- `trace 10` is safe; `trace 5` once crashed the firmware.

## Files, network

- `pd->file->write` of ~2 KB or more from a coroutine's own stack failed ("I/O error", then every
  open "unknown uC-FS error: 1414" until a restart). Write from the update callback's stack.
- Renaming onto an existing file fails on the device's file system: delete first.
- Network (OS 2.7+, firmware 3.1.2, HoMM2's measurements): an HTTPS request costs ~3.5 s (TLS each
  time), plain HTTP with keep-alive ~0.2 s; request bodies up to 8 KB and answers up to 16 KB were
  reliable; `pd->network->setEnabled()` called from the update callback froze the game.
