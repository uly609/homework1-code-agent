from __future__ import annotations


def safe_divide(a: float, b: float) -> float:
    """Return a / b with explicit zero-division guard."""
    if b == 0:
        raise ValueError("denominator must not be zero")
    return a / b
