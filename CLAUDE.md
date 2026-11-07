# PlaydateAITools — notes for Claude

This repository is the Playdate toolkit itself (pdtool + pdtools.h + the `playdate` skill).
For using it on a game, read `skills/playdate/SKILL.md`.

- After changing `pdtools/`, run its tests: `python -m unittest discover -s tests` (no device or
  SDK needed); add a test for what changed where it can be tested without hardware.
- After changing `pdtools/` or `runtime/pdtools.h`, run the selftest on both targets:
  `python pdtool.py build examples/selftest -t all`, then `sim run` and `device run --install`
  with `examples/selftest/test.txt` (commands in README.md). The device is a Rev A on USB.
- Keep README.md, SKILL.md and docs/ in step with the code (script commands, log line formats
  `pdt fps` / `pdt perf` are parsed by `pdtools/perf.py`).
- Record new device measurements in docs/hardware.md with where they came from.
- pdtools.h must stay plain C99 that MSVC and arm-none-eabi-gcc both compile without warnings
  (`-Wdouble-promotion`: cast floats passed to printf-style calls).
- Write files containing backslashes with the Write/Edit tools: Git Bash heredocs eat them here.
