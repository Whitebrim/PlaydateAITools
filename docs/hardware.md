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
- The game binary, its globals and the heaps live in the external RAM (0x60000000...). The
  update callback's stack is in the internal DTCM (0x2000xxxx; the `pdt base` line prints where
  code, stack and heap are), which is much faster but small: the 61,800-byte `STACK_SIZE` of
  `C_API/buildsupport/playdate.cmake` is not what the game gets. On a Rev A, 8 KB of locals in
  the update callback were fine and 18 KB froze the whole device (dead console, manual
  restart). The SDK's device build gives the game's own `malloc` (newlib, via `setup.c`) an
  8 MB heap; `pd->system->realloc` uses the system's heap. The console's `stats` shows
  `mem total` ~16.4 MB.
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

Memory and code fetches (`call membench` in the selftest, Rev A, firmware 3.1.2):

| What | Cost |
|---|---|
| 32-byte cache line from external RAM (heap, globals): read, sequential or random | ~1.5 us |
| ... written (sequential) | ~1.5 us |
| Read within a cached 2 KB block | ~20 ns |
| Stack (DTCM): a 32-byte line read / written | ~75 ns / ~65 ns |
| Stack: random read within 8 KB | ~20 ns |
| Call into code in the I-cache / into code that is not | ~0.1 us / ~1.6 us |
| A random line read, then ~2 us of arithmetic / the same with the line preloaded (`__builtin_prefetch`: PLD) a read ahead | ~2.37 us / ~1.98 us: the preload hides the fetch |
| ... with no work between the reads, preloaded 1-4 reads ahead | ~1.49 us: no gain, fills do not overlap one another |

So at 30 fps a frame has room for about 20,000 cache misses, data and code together, and
nothing else. Sequential access is no cheaper than random: a line is a line. A preload pays
where a loop does ~1.5 us of work per line it reads and the bus is idle meanwhile; where the
loop's code and data miss anyway it only moves a fill into the way of another one.

From the Portal port (portal64 on a software N64 renderer, 2026-10/11):

| What | Cost |
|---|---|
| `pd->graphics->getFrame()` | in the DTCM (0x2000xxxx): writing the frame is cheap |
| A 64-vertex mesh chunk, vertices transformed and triangles culled (code and data cached) | ~0.7 us a vertex, ~1-2 us a triangle |
| Writing a 24-byte triangle record to the heap, reading it back later | ~1.8 us, ~1.5 us |
| A function call that sets up a loop, for a span of 1-2 pixels | ~1 us: draw short spans inline |
| A game's per-frame logic in ~100 KB of portable C (portal64: physics, player, objects) | 10-25 ms, spread over hundreds of functions: instruction-cache misses, not arithmetic |

- Constants the compiler puts in literal pools are data reads of the code's memory: they go
  through the D-cache like any other external RAM.
- A raycast across a level (portal64's turret laser sight: BVH, rooms, dynamic objects) cost
  ~0.8 ms: twelve per frame were 10 ms.
- `-Os` was slower than `-O2` for portal64's game code too (+2 ms of 24).
- PLD in the 3D layer's rows (each triangle record preloaded while the one before is set up):
  -1 ms of ~12 in busy frames. In the mesh loops (vertices, triangles read in order): nothing;
  before records written: slower.
- The sound engine costs ~3 ms of a 40 ms frame (~8% of the CPU: `fillSampleBuffer` and its
  interrupts) whenever anything plays. How many sources hardly matters (one clip instead of four:
  ~1 ms), nor 22 or 44 kHz clips, nor a loop streamed or in memory; a game with no sound playing
  saves it all.
- Reading address 0 (the instruction TCM) faults: the firmware's MPU guards it (MemManage, data
  access violation); a game cannot put code there.

Lessons from those ports:

- Work that touches more than the 4 KB caches hold is bound by misses, not by instructions:
  keep hot buffers small or on the update callback's stack, data used together in the same
  lines, and per-item code paths short (Portal's renderer draws its 3D layer in bands whose
  colour and depth buffers are stack arrays).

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
- Reading a file from the game's .pdx into memory in one `pd->file->read` (Rev A, Portal's
  visibility sets): 280 KB in 49 ms, 700 KB in ~90 ms (~7 MB/s), from the update callback's stack.
- Network (OS 2.7+, firmware 3.1.2, HoMM2's measurements): an HTTPS request costs ~3.5 s (TLS each
  time), plain HTTP with keep-alive ~0.2 s; request bodies up to 8 KB and answers up to 16 KB were
  reliable; `pd->network->setEnabled()` called from the update callback froze the game.
