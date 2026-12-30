"""Decimal-precision dimensional inspection & tolerance evaluation engine.

Supports symmetric and asymmetric tolerances with explicit compatible units
and configurable inclusive/exclusive boundaries. Never invents tolerances and
never silently replaces the inspector's required final approval decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any


class DimensionalCheckError(ValueError):
    """Raised when inspection criteria or measured inputs are invalid."""


@dataclass(frozen=True)
class CriterionResult:
    name: str
    unit: str
    expected: str | None
    lower_tol: str | None
    upper_tol: str | None
    min_allowed: str | None
    max_allowed: str | None
    measured: str | None
    deviation: str | None
    status: str  # "PASS", "FAIL", "NOT_MEASURED", "MANUAL"


def _to_dec(val: Any, label: str) -> Decimal:
    try:
        d = Decimal(str(val).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DimensionalCheckError(f"Invalid numeric value for {label}: {val}") from exc
    if not d.is_finite():
        raise DimensionalCheckError(f"Non-finite numeric value for {label}.")
    return d


def evaluate_measurements(
    checks: list[dict[str, Any]],
) -> tuple[str, list[CriterionResult]]:
    """Evaluate a list of measurement check dicts and return (overall_status, details).

    Each dict accepts:
      - name: str
      - unit: str (e.g. 'mm', 'kg')
      - measured_unit: optional str (must match unit when provided!)
      - expected: optional numeric/str
      - lower_tol: optional non-negative numeric/str (expected - lower_tol)
      - upper_tol: optional non-negative numeric/str (expected + upper_tol)
      - measured: optional numeric/str (None means unknown, NOT zero!)
      - inclusive: bool (default True)
      - required: bool (default True)
    """
    results: list[CriterionResult] = []
    any_fail = False
    any_pass = False

    for c in checks:
        name = str(c.get("name", "")).strip() or "Measurement"
        unit = str(c.get("unit", "")).strip()
        if not unit:
            raise DimensionalCheckError(f"Measurement unit is required for '{name}'.")
        m_unit = c.get("measured_unit")
        if (
            m_unit is not None
            and str(m_unit).strip()
            and str(m_unit).strip().lower() != unit.lower()
        ):
            raise DimensionalCheckError(
                f"Unit mismatch for '{name}': expected '{unit}', got '{m_unit}'."
            )

        inclusive = bool(c.get("inclusive", True))
        required = bool(c.get("required", True))

        exp_raw = c.get("expected")
        lt_raw = c.get("lower_tol")
        ut_raw = c.get("upper_tol")
        meas_raw = c.get("measured")

        expected = _to_dec(exp_raw, f"{name}.expected") if exp_raw not in (None, "") else None
        lower_tol = _to_dec(lt_raw, f"{name}.lower_tol") if lt_raw not in (None, "") else None
        upper_tol = _to_dec(ut_raw, f"{name}.upper_tol") if ut_raw not in (None, "") else None
        measured = _to_dec(meas_raw, f"{name}.measured") if meas_raw not in (None, "") else None

        if lower_tol is not None and lower_tol < 0:
            raise DimensionalCheckError(f"Lower tolerance for '{name}' cannot be negative.")
        if upper_tol is not None and upper_tol < 0:
            raise DimensionalCheckError(f"Upper tolerance for '{name}' cannot be negative.")

        min_allowed = (
            expected - lower_tol if (expected is not None and lower_tol is not None) else None
        )
        max_allowed = (
            expected + upper_tol if (expected is not None and upper_tol is not None) else None
        )
        if min_allowed is not None and max_allowed is not None and min_allowed > max_allowed:
            raise DimensionalCheckError(f"Invalid tolerance window for '{name}'.")

        deviation = (
            measured - expected if (measured is not None and expected is not None) else None
        )

        if measured is None:
            if required:
                status = "FAIL"
                any_fail = True
            else:
                status = "NOT_MEASURED"
        elif min_allowed is None and max_allowed is None:
            status = "MANUAL"
        else:
            ok_low = True
            ok_high = True
            if min_allowed is not None:
                ok_low = measured >= min_allowed if inclusive else measured > min_allowed
            if max_allowed is not None:
                ok_high = measured <= max_allowed if inclusive else measured < max_allowed
            if ok_low and ok_high:
                status = "PASS"
                any_pass = True
            else:
                status = "FAIL"
                any_fail = True

        results.append(
            CriterionResult(
                name=name,
                unit=unit,
                expected=str(expected) if expected is not None else None,
                lower_tol=str(lower_tol) if lower_tol is not None else None,
                upper_tol=str(upper_tol) if upper_tol is not None else None,
                min_allowed=str(min_allowed) if min_allowed is not None else None,
                max_allowed=str(max_allowed) if max_allowed is not None else None,
                measured=str(measured) if measured is not None else None,
                deviation=str(deviation) if deviation is not None else None,
                status=status,
            )
        )

    if any_fail:
        return "FAIL", results
    if any_pass:
        return "PASS", results
    return "MANUAL", results
