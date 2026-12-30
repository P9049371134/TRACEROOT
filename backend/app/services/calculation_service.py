"""Authoritative Decimal-based engineering geometry, weight, and INR cost calculations.

Includes:
- Exact unit-aware LOT_QUANTITY vs SERIALIZED calculations (never double-multiplies kg).
- Deterministic minor-unit (integer paise) largest-remainder proportional cost allocation
  so `sum(item_costs) == batch_cost` exactly (zero paise discrepancy!).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.models.enums import AreaProvenance, PricingMode, ShapeType, TrackingMode, WeightProvenance

PI = Decimal("3.1415926535897932384626433832795028841971")
MM3_PER_M3 = Decimal("1000000000")
MM2_PER_M2 = Decimal("1000000")
AREA_QUANT = Decimal("0.0001")
VOL_QUANT = Decimal("0.0001")
CURRENCY_QUANT = Decimal("0.01")
WEIGHT_STORE_QUANT = Decimal("0.000001")
PAISE_FACTOR = Decimal("100")


class CalculationError(ValueError):
    """Raised when engineering dimensions, densities, quantities, units, or prices are invalid."""


@dataclass(frozen=True)
class CalculationResult:
    area_mm2: Decimal | None
    total_area_mm2: Decimal | None
    total_area_m2: Decimal | None
    area_provenance: str
    volume_mm3: Decimal | None
    estimated_weight_kg: Decimal | None
    total_estimated_weight_kg: Decimal | None
    weight_provenance: str
    unrounded_unit_cost_inr: Decimal | None
    unrounded_total_cost_inr: Decimal | None
    unit_cost_inr: Decimal | None
    total_cost_inr: Decimal | None
    allocated_item_costs_inr: tuple[Decimal, ...] = ()


def _require_pos(value: Decimal | None, label: str) -> Decimal:
    if value is None or value <= 0:
        raise CalculationError(f"{label} must be a positive number.")
    return value


def _round_q(value: Decimal | None, quant: Decimal) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(quant, rounding=ROUND_HALF_UP)


def allocate_cost_inr(total_cost_inr: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Allocate `total_cost_inr` across `weights` in integer paise (largest-remainder method).

    Guarantees:
    - `sum(result) == total_cost_inr.quantize(Decimal('0.01'), ROUND_HALF_UP)` EXACTLY.
    - Equal weights allocate cleanly (e.g. 81778.13 across 5 -> 16355.63 × 3 + 16355.62 × 2).
    - Deterministic tie-breaking by item index (earlier items receive residual paise).
    """
    if not weights:
        raise CalculationError("Cannot allocate cost across zero items.")
    if any(w <= 0 for w in weights):
        raise CalculationError("Allocation weights must all be strictly positive.")

    total_rounded = total_cost_inr.quantize(CURRENCY_QUANT, rounding=ROUND_HALF_UP)
    total_paise = int((total_rounded * PAISE_FACTOR).to_integral_value())

    with localcontext() as ctx:
        ctx.prec = 28
        weight_sum = sum(weights, Decimal("0"))
        exact_shares = [(Decimal(total_paise) * w) / weight_sum for w in weights]
        floors = [int(share) for share in exact_shares]
        remainders = [exact_shares[i] - Decimal(floors[i]) for i in range(len(weights))]

    residual = total_paise - sum(floors)
    order = sorted(range(len(weights)), key=lambda i: (-remainders[i], i))
    for i in order[:residual]:
        floors[i] += 1

    return [(Decimal(p) / PAISE_FACTOR).quantize(CURRENCY_QUANT) for p in floors]


def calculate_material_metrics(
    *,
    shape_type: str,
    density_kg_m3: Decimal,
    quantity: Decimal,
    tracking_mode: str = TrackingMode.SERIALIZED.value,
    unit: str = "pcs",
    length_mm: Decimal | None = None,
    width_mm: Decimal | None = None,
    thickness_mm: Decimal | None = None,
    diameter_mm: Decimal | None = None,
    inner_diameter_mm: Decimal | None = None,
    base_mm: Decimal | None = None,
    height_mm: Decimal | None = None,
    declared_area_mm2: Decimal | None = None,
    measured_weight_kg: Decimal | None = None,
    pricing_mode: str | None = None,
    unit_price: Decimal | None = None,
) -> CalculationResult:
    """Compute exact area, volume, estimated weight, INR cost, and exact item allocations."""
    _require_pos(density_kg_m3, "Density (kg/m³)")
    _require_pos(quantity, "Quantity")
    norm_unit = unit.strip().lower()

    if tracking_mode == TrackingMode.SERIALIZED.value:
        if norm_unit != "pcs":
            raise CalculationError("Serialized tracking requires unit 'pcs'.")
        if quantity != quantity.to_integral_value() or quantity < 1:
            raise CalculationError("Serialized quantity must be a positive whole number.")
    elif tracking_mode == TrackingMode.LOT_QUANTITY.value:
        if norm_unit not in {"kg", "tonne", "pcs", "m", "m2", "mm2"}:
            raise CalculationError(f"Unsupported lot unit '{unit}'.")
    else:
        raise CalculationError(f"Unsupported tracking mode '{tracking_mode}'.")

    if thickness_mm is not None and thickness_mm <= 0:
        raise CalculationError("Thickness (mm) must be a positive number.")
    if measured_weight_kg is not None and measured_weight_kg <= 0:
        raise CalculationError("Measured weight (kg) must be a positive number.")
    if unit_price is not None and unit_price < 0:
        raise CalculationError("Unit price must be zero or positive.")

    with localcontext() as ctx:
        ctx.prec = 28

        area_raw: Decimal | None = None
        area_prov = AreaProvenance.UNKNOWN.value

        if shape_type in (ShapeType.RECTANGULAR_SHEET.value, ShapeType.PLATE.value):
            length_val = _require_pos(length_mm, "Length (mm)")
            width_val = _require_pos(width_mm, "Width (mm)")
            _require_pos(thickness_mm, "Thickness (mm)")
            area_raw = length_val * width_val
            area_prov = AreaProvenance.CALCULATED_FORMULA.value

        elif shape_type == ShapeType.CIRCULAR_SHEET.value:
            diam_val = _require_pos(diameter_mm, "Diameter (mm)")
            _require_pos(thickness_mm, "Thickness (mm)")
            area_raw = (PI * diam_val * diam_val) / Decimal("4")
            area_prov = AreaProvenance.CALCULATED_FORMULA.value

        elif shape_type == ShapeType.RING.value:
            outer_d = _require_pos(diameter_mm, "Outer diameter (mm)")
            inner_d = _require_pos(inner_diameter_mm, "Inner diameter (mm)")
            if inner_d >= outer_d:
                raise CalculationError("Inner diameter must be smaller than outer diameter.")
            _require_pos(thickness_mm, "Thickness (mm)")
            area_raw = (PI * (outer_d * outer_d - inner_d * inner_d)) / Decimal("4")
            area_prov = AreaProvenance.CALCULATED_FORMULA.value

        elif shape_type == ShapeType.TRIANGULAR_PLATE.value:
            base_val = _require_pos(base_mm, "Base (mm)")
            height_val = _require_pos(height_mm, "Perpendicular height (mm)")
            _require_pos(thickness_mm, "Thickness (mm)")
            area_raw = (base_val * height_val) / Decimal("2")
            area_prov = AreaProvenance.CALCULATED_FORMULA.value

        elif shape_type in (
            ShapeType.IRREGULAR_SHEET.value,
            ShapeType.CUT_COMPONENT.value,
            ShapeType.REUSABLE_REMNANT.value,
        ):
            if declared_area_mm2 is not None:
                area_raw = _require_pos(declared_area_mm2, "Declared area (mm²)")
                area_prov = AreaProvenance.DECLARED_MEASURED.value
        else:
            if declared_area_mm2 is not None:
                area_raw = _require_pos(declared_area_mm2, "Declared area (mm²)")
                area_prov = AreaProvenance.DECLARED_MEASURED.value

        is_count_qty = norm_unit == "pcs"
        total_area_raw = (area_raw * quantity) if (area_raw is not None and is_count_qty) else None
        total_area_m2_raw = (total_area_raw / MM2_PER_M2) if total_area_raw is not None else None

        volume_raw: Decimal | None = None
        weight_raw: Decimal | None = None
        if area_raw is not None and thickness_mm is not None:
            volume_raw = area_raw * thickness_mm
            weight_raw = (volume_raw * density_kg_m3) / MM3_PER_M3

        # Unit-aware total weight (never multiply kg lot quantity by geometric piece weight!)
        total_weight_raw: Decimal | None
        if tracking_mode == TrackingMode.LOT_QUANTITY.value and norm_unit == "kg":
            total_weight_raw = measured_weight_kg if measured_weight_kg is not None else quantity
        elif tracking_mode == TrackingMode.LOT_QUANTITY.value and norm_unit == "tonne":
            total_weight_raw = (
                measured_weight_kg
                if measured_weight_kg is not None
                else quantity * Decimal("1000")
            )
        elif is_count_qty:
            total_weight_raw = (weight_raw * quantity) if weight_raw is not None else None
        else:
            total_weight_raw = measured_weight_kg

        if measured_weight_kg is not None:
            weight_prov = WeightProvenance.MEASURED_ACTUAL.value
        elif total_weight_raw is not None:
            weight_prov = WeightProvenance.ESTIMATED_THEORETICAL.value
        else:
            weight_prov = WeightProvenance.UNKNOWN.value

        # Financial calculation
        unrounded_unit_cost: Decimal | None = None
        unrounded_total_cost: Decimal | None = None
        allocated: tuple[Decimal, ...] = ()

        if pricing_mode is not None and unit_price is not None:
            if pricing_mode == PricingMode.PER_KG.value:
                if tracking_mode == TrackingMode.LOT_QUANTITY.value and norm_unit in {
                    "kg",
                    "tonne",
                }:
                    eff_total_wt = total_weight_raw
                elif is_count_qty:
                    eff_item_wt = (
                        measured_weight_kg if measured_weight_kg is not None else weight_raw
                    )
                    eff_total_wt = (eff_item_wt * quantity) if eff_item_wt is not None else None
                else:
                    eff_total_wt = measured_weight_kg

                if eff_total_wt is None:
                    raise CalculationError(
                        "Weight (calculated or measured) is required for PER_KG pricing."
                    )
                unrounded_total_cost = eff_total_wt * unit_price
                unrounded_unit_cost = (
                    unrounded_total_cost / quantity if is_count_qty else unrounded_total_cost
                )

            elif pricing_mode == PricingMode.PER_ITEM.value:
                if not is_count_qty:
                    raise CalculationError(
                        "PER_ITEM pricing is only valid for piece-count ('pcs') quantities."
                    )
                unrounded_unit_cost = unit_price
                unrounded_total_cost = unit_price * quantity

            elif pricing_mode == PricingMode.PER_BATCH.value:
                unrounded_total_cost = unit_price
                unrounded_unit_cost = (
                    unit_price / quantity if is_count_qty else unit_price
                )
            else:
                raise CalculationError(f"Unsupported pricing mode: {pricing_mode}")

            item_count = int(quantity) if tracking_mode == TrackingMode.SERIALIZED.value else 1
            alloc_list = allocate_cost_inr(
                unrounded_total_cost, [Decimal("1")] * item_count
            )
            allocated = tuple(alloc_list)

        return CalculationResult(
            area_mm2=_round_q(area_raw, AREA_QUANT),
            total_area_mm2=_round_q(total_area_raw, AREA_QUANT),
            total_area_m2=(
                total_area_m2_raw.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
                if total_area_m2_raw is not None
                else None
            ),
            area_provenance=area_prov,
            volume_mm3=_round_q(volume_raw, VOL_QUANT),
            estimated_weight_kg=(
                weight_raw.quantize(WEIGHT_STORE_QUANT, rounding=ROUND_HALF_UP).normalize()
                if weight_raw is not None
                else None
            ),
            total_estimated_weight_kg=(
                total_weight_raw.quantize(WEIGHT_STORE_QUANT, rounding=ROUND_HALF_UP).normalize()
                if total_weight_raw is not None
                else None
            ),
            weight_provenance=weight_prov,
            unrounded_unit_cost_inr=unrounded_unit_cost,
            unrounded_total_cost_inr=unrounded_total_cost,
            unit_cost_inr=_round_q(unrounded_unit_cost, CURRENCY_QUANT),
            total_cost_inr=_round_q(unrounded_total_cost, CURRENCY_QUANT),
            allocated_item_costs_inr=allocated,
        )
