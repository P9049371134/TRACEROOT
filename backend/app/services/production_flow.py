"""Read the recorded production trail. Never infer a link from a grade or heat number."""

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

# Each material output can have more than one assignment over its lifetime.
# Keep removed assignments separate and retain plans with no outputs.
_FLOW = text("""
SELECT op.id AS cut_id, op.code AS cut, op.status AS cut_status, op.is_demo,
       b.id AS batch_id, b.code AS batch, b.heat_number AS heat,
       src.id AS source_id, src.code AS source, src.quality_disposition AS source_qc,
       b.quality_disposition AS batch_qc, co.component_name AS part,
       m.id AS item_id, m.code AS item, m.status AS stock,
       m.quality_disposition AS item_qc, co.output_class AS kind,
       pa.status AS assignment, pi.id AS instance_id, pi.serial_number AS serial,
       wo.code AS work_order, next_op.code AS recut, next_op.id AS recut_id
FROM cutting_operations op
JOIN cutting_inputs ci ON ci.org_id=op.org_id AND ci.cutting_operation_id=op.id
JOIN material_items src ON src.org_id=op.org_id AND src.id=ci.material_item_id
JOIN material_batches b ON b.org_id=op.org_id AND b.id=src.batch_id
LEFT JOIN cutting_outputs co ON co.org_id=op.org_id AND co.cutting_operation_id=op.id
    AND co.material_item_id IS NOT NULL
LEFT JOIN material_items m ON m.org_id=op.org_id AND m.id=co.material_item_id
LEFT JOIN product_assignments pa ON pa.org_id=op.org_id AND pa.material_item_id=m.id
LEFT JOIN product_instances pi ON pi.org_id=op.org_id AND pi.id=pa.product_instance_id
LEFT JOIN assembly_work_orders wo ON wo.org_id=op.org_id AND wo.id=pi.assembly_work_order_id
LEFT JOIN (cutting_inputs ci2 JOIN cutting_operations next_op
    ON ci2.org_id=next_op.org_id AND ci2.cutting_operation_id=next_op.id
    AND next_op.status='COMPLETED')
    ON ci2.org_id=op.org_id AND ci2.material_item_id=m.id
WHERE op.org_id=:org AND (:mode='all' OR op.is_demo=(:mode='sample'))
  AND (:q='' OR strpos(lower(concat_ws(' ',b.code,b.heat_number,src.code,op.code,
            m.code,co.component_name,pi.serial_number,wo.code,next_op.code)), :q)>0)
ORDER BY op.created_at DESC, op.id, m.code, pa.created_at DESC, pa.id
LIMIT 31 OFFSET :offset
""")


def production_flow(db: Session, org: uuid.UUID, search: str, mode: str, page: int) -> dict:
    rows = (
        db.execute(
            _FLOW, dict(org=org, q=search.strip().lower(), mode=mode, offset=(page - 1) * 30)
        )
        .mappings()
        .all()
    )
    return {"items": [dict(row) for row in rows[:30]], "has_more": len(rows) > 30}
