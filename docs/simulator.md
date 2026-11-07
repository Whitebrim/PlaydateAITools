# The Playdate Simulator

- `PlaydateSimulator.exe <game.pdx>` starts a game; there is no command-line option for input,
  screenshots or logs, and it writes nothing to stdout or to a log file. A game built with
  `runtime/pdtools.h` gets all three through its Data folder: `<SDK>/Disk/Data/<bundleID>/pdt/`
  (`script.txt` in, `log.txt` and `shot_*.pbm` out). `pdtool sim run` sets that up, starts the
  Simulator, waits for "pdt done" (or `--until`), stops it and converts the screenshots.
- It is the game compiled for the PC (a DLL on Windows): a Debug build runs 20-50x slower than a
  Release one, and both are hundreds to thousands of times faster than the device. Use it for
  logic, layout and screenshots, never for speed.
- While it runs it connects to a Playdate on USB and keeps the serial port: `pdtool sim kill`.
- It leaves a `.sentry-native` folder in its working directory; pdtool starts it from a temp folder.
- Two Simulators can run at once (HoMM2's network game was tested that way); they share the Data
  folder. `pdtool sim run` refuses to start next to one unless `--kill` (stops it) or `--beside`;
  beside one running the same game it cannot run (they would share the script and the log).
- Its Lua console (window menu) accepts `!msg <text>`, which reaches the game's serial message
  callback like the device's `msg`.
- Settings live in `%LOCALAPPDATA%\Playdate Simulator\Playdate Simulator.ini`.
