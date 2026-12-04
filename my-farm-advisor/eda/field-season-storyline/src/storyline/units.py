"""Unit conversions for the American agronomic storyline.

The runtime weather product is metric (degrees Celsius, millimetres). The
storyline reports Fahrenheit, inches, and Fahrenheit degree-days so the
dashboard matches US agronomic practice.
"""

from __future__ import annotations

import numpy as np

MM_PER_INCH = 25.4
GDD_BASE_F = 50.0
GDD_CAP_F = 86.0
GDD_FLOOR_F = 50.0


def mm_to_inches(value):
    """Convert millimetres to inches (1 in = 25.4 mm)."""

    return np.asarray(value, dtype="float64") / MM_PER_INCH


def inches_to_mm(value):
    """Convert inches to millimetres."""

    return np.asarray(value, dtype="float64") * MM_PER_INCH


def c_to_f(value):
    """Convert degrees Celsius to degrees Fahrenheit."""

    return np.asarray(value, dtype="float64") * 9.0 / 5.0 + 32.0


def f_to_c(value):
    """Convert degrees Fahrenheit to degrees Celsius."""

    return (np.asarray(value, dtype="float64") - 32.0) * 5.0 / 9.0


def daily_gdd_fahrenheit(
    tmax_f,
    tmin_f,
    *,
    base_f: float = GDD_BASE_F,
    cap_f: float = GDD_CAP_F,
    floor_f: float = GDD_FLOOR_F,
):
    """Modified corn GDU accumulation at 50 F base and 86 F cap.

    ``max(((min(Tmax, 86) + max(Tmin, 50)) / 2) - 50, 0)``. This is the
    Fahrenheit-equivalent of the metric base 10 C / cap 30 C / floor 10 C
    calculation.
    """

    tmax_f = np.asarray(tmax_f, dtype="float64")
    tmin_f = np.asarray(tmin_f, dtype="float64")
    capped_max = np.minimum(tmax_f, cap_f)
    floored_min = np.maximum(tmin_f, floor_f)
    return np.maximum(((capped_max + floored_min) / 2.0) - base_f, 0.0)
