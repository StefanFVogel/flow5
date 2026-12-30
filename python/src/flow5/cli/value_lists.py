"""Number lists on the command line: ``start:end:step`` ranges, comma lists and ``NAME=VALUE`` gains."""

import argparse
import math

RANGE_SEPARATOR = ":"
LIST_SEPARATOR = ","
GAIN_SEPARATOR = "="
RANGE_PARTS = 3
BRACKET_PARTS = 2
MAX_VALUES = 10_000  # bound on the points one range expands to
END_TOLERANCE = 1.0e-9  # in steps; keeps the end of 0:1:0.1 despite rounding
VALUE_DIGITS = 12  # 0.1 * 3 is written as 0.3, not 0.30000000000000004


def parse_values(text: str) -> list[float]:
    """Values given as ``start:end:step`` (end included), a comma list ``0,2,5`` or a single number.

    Raises:
        argparse.ArgumentTypeError: If the text is no such list or a value is not finite.
    """
    if RANGE_SEPARATOR in text:
        return _expand_range(text)
    return _finite_numbers(text.split(LIST_SEPARATOR), text)


def parse_number(text: str) -> float:
    """One finite number.

    Raises:
        argparse.ArgumentTypeError: If the text is not a finite number.
    """
    return _finite_numbers([text], text)[0]


def parse_bracket(text: str) -> tuple[float, float]:
    """Interval ``low:high`` of the control variable.

    Raises:
        argparse.ArgumentTypeError: If the text is not two finite numbers with low < high.
    """
    parts = text.split(RANGE_SEPARATOR)
    if len(parts) != BRACKET_PARTS:
        raise argparse.ArgumentTypeError(f"{text!r}: give the interval as low:high")
    low, high = _finite_numbers(parts, text)
    if not low < high:
        raise argparse.ArgumentTypeError(f"{text!r}: low must be below high")
    return low, high


def parse_gain(text: str) -> tuple[str, float]:
    """Gain of one flap as ``NAME=VALUE``; the name may contain spaces but no ``=``.

    Raises:
        argparse.ArgumentTypeError: If the text has no name or no finite value.
    """
    name, separator, value = text.rpartition(GAIN_SEPARATOR)
    if not separator or not name:
        raise argparse.ArgumentTypeError(f"{text!r}: give a flap gain as NAME=VALUE")
    return name, _finite_numbers([value], text)[0]


def parse_range(text: str) -> tuple[float, float, float]:
    """Range ``start:end:step`` whose step leads from start to end, with at most ``MAX_VALUES`` values.

    Raises:
        argparse.ArgumentTypeError: If the text is no such range.
    """
    parts = text.split(RANGE_SEPARATOR)
    if len(parts) != RANGE_PARTS:
        raise argparse.ArgumentTypeError(f"{text!r}: give a range as start:end:step")
    start, end, step = _finite_numbers(parts, text)
    if step == 0.0 or (end - start) * step < 0.0:
        raise argparse.ArgumentTypeError(f"{text!r}: the step must lead from start to end")
    if _range_count(start, end, step) > MAX_VALUES:
        raise argparse.ArgumentTypeError(f"{text!r}: more than {MAX_VALUES} values")
    return start, end, step


def _expand_range(text: str) -> list[float]:
    start, end, step = parse_range(text)
    return [round(start + i * step, VALUE_DIGITS) for i in range(_range_count(start, end, step))]


def _range_count(start: float, end: float, step: float) -> int:
    return math.floor((end - start) / step + END_TOLERANCE) + 1


def _finite_numbers(parts: list[str], text: str) -> list[float]:
    try:
        values = [float(part) for part in parts]
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number list") from None
    if not all(math.isfinite(value) for value in values):
        raise argparse.ArgumentTypeError(f"{text!r}: values must be finite")
    return values
