"""The text of a game's log: the console's output (with the firmware's PC samples cut into it) and the lines
worth showing while a test runs. No third-party modules: `pdtool perf` and `trace` need none."""
import re

# A sample of the firmware's PC sampler (`trace N`): "~tr: 0x<pc>\t<task>\n". The firmware prints it wherever the
# console's output is, in the middle of a line of the game too ("pdt rea~tr: 0x6001f2a4\tgameTask\ndy").
SAMPLE_RE = re.compile(r'~tr: 0x([0-9a-fA-F]+)(?:\t(\S*))?\r?\n?')
_COMPLETE_SAMPLE_RE = re.compile(r'~tr: 0x[0-9a-fA-F]+(?:\t\S*)?\r?\n')


def strip_samples(text: str, complete_only: bool = False) -> str:
    """The text without the PC samples. complete_only: only the samples whose line has ended (a sample still on
    its way stays, to be taken out once the rest of it has come)."""
    return (_COMPLETE_SAMPLE_RE if complete_only else SAMPLE_RE).sub('', text)


# Shown while a test runs: the lines of pdtools.h and those that look like trouble. The log keeps every line, and
# the once-a-second "pdt fps" lines come back as the table at the end.
_NOTABLE_RE = re.compile(r'^pdt (?!fps )|error|crash|assert|fault|exception|panic|warning', re.IGNORECASE)


def notable(line: str) -> bool:
    return bool(_NOTABLE_RE.search(line))


# The script stopped on a failure: pdt_fail() of the game, a `waitfor` that timed out.
_FAILED_RE = re.compile(r'^pdt failed ?(.*?)\r?$', re.MULTILINE)

# The line a test script's run ends on, done or failed: the default --until of `sim run` and `device run`.
SCRIPT_END = r'^pdt (done|failed)'


def failures(text: str) -> list:
    """The reasons of the log's "pdt failed REASON" lines."""
    return [m.group(1) for m in _FAILED_RE.finditer(strip_samples(text))]
