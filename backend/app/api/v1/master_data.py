"""Master data REST APIs: Suppliers, Customers, Material Grades, Warehouses, Locations."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.core.audit import record_audit_event
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.party import Customer, Supplier
from app.schemas.master_data import (
    MaterialGradeCreate,
    MaterialGradeDTO,
    MaterialGradeUpdate,
    PageResponse,
    PartyCreate,
    PartyDTO,
    PartyUpdate,
    StorageLocationCreate,
    StorageLocationDTO,
    StorageLocationUpdate,
    WarehouseCreate,
    WarehouseDTO,
    WarehouseUpdate,
)
from app.services.auth_service import AuthError
from app.services.sequence_service import allocate_code

router = APIRouter(prefix="/master", tags=["master-data"])


def _req_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _party_dto(row: Supplier | Customer) -> PartyDTO:
    return PartyDTO(
        id=row.id,
        code=row.code,
        company_name=row.company_name,
        contact_person=row.contact_person,
        contact_email=row.contact_email,
        contact_phone=row.contact_phone,
        address=row.address,
        city=row.city,
        state=row.state,
        postal_code=row.postal_code,
        country=row.country,
        gstin=row.gstin,
        external_reference=row.external_reference,
        notes=row.notes,
        is_active=row.is_active,
        version=row.version,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )


def _grade_dto(row: MaterialGrade) -> MaterialGradeDTO:
    return MaterialGradeDTO(
        id=row.id,
        code=row.code,
        material_family=row.material_family,
        grade_name=row.grade_name,
        specification_standard=row.specification_standard,
        density_kg_m3=str(row.density_kg_m3),
        density_source=row.density_source,
        description=row.description,
        is_active=row.is_active,
        version=row.version,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )


def _warehouse_dto(row: Warehouse) -> WarehouseDTO:
    return WarehouseDTO(
        id=row.id,
        code=row.code,
        name=row.name,
        address=row.address,
        is_active=row.is_active,
        version=row.version,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )


def _location_dto(row: StorageLocation, warehouse_name: str | None = None) -> StorageLocationDTO:
    return StorageLocationDTO(
        id=row.id,
        code=row.code,
        warehouse_id=row.warehouse_id,
        warehouse_name=warehouse_name,
        parent_location_id=row.parent_location_id,
        name=row.name,
        location_type=row.location_type,
        rack_code=row.rack_code,
        bin_code=row.bin_code,
        description=row.description,
        capacity_qty=str(row.capacity_qty) if row.capacity_qty is not None else None,
        capacity_unit=row.capacity_unit,
        is_active=row.is_active,
        version=row.version,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )


def _check_location_cycle(
    db: Session, org_id: uuid.UUID, location_id: uuid.UUID, new_parent_id: uuid.UUID | None
) -> None:
    if new_parent_id is None:
        return
    if new_parent_id == location_id:
        raise AuthError(422, "LOCATION_CYCLE", "A storage location cannot be its own parent.")
    seen: set[uuid.UUID] = {location_id}
    curr: uuid.UUID | None = new_parent_id
    while curr is not None:
        if curr in seen:
            raise AuthError(
                422, "LOCATION_CYCLE", "This parent assignment would create a location cycle."
            )
        seen.add(curr)
        parent_row = db.scalar(
            select(StorageLocation.parent_location_id).where(
                StorageLocation.org_id == org_id,
                StorageLocation.id == curr,
            )
        )
        curr = parent_row


# ---- Suppliers ----


@router.get("/suppliers", response_model=PageResponse[PartyDTO])
def list_suppliers(
    search: str = Query(default=""),
    active_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("suppliers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[PartyDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(Supplier).where(Supplier.org_id == org_id)
    if active_only:
        q = q.where(Supplier.is_active.is_(True))
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(or_(Supplier.code.ilike(pat), Supplier.company_name.ilike(pat)))
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(
        q.order_by(Supplier.company_name.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return PageResponse(
        items=[_party_dto(r) for r in rows], total=total, page=page, page_size=page_size
    )


@router.post("/suppliers", response_model=PartyDTO, status_code=201)
def create_supplier(
    payload: PartyCreate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("suppliers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PartyDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    code = allocate_code(db, org_id=org_id, entity_key="supplier")
    sup = Supplier(
        org_id=org_id,
        code=code,
        company_name=payload.company_name.strip(),
        contact_person=payload.contact_person,
        contact_email=payload.contact_email,
        contact_phone=payload.contact_phone,
        address=payload.address,
        city=payload.city,
        state=payload.state,
        postal_code=payload.postal_code,
        country=payload.country.strip() or "India",
        gstin=payload.gstin.strip().upper() if payload.gstin else None,
        external_reference=payload.external_reference,
        notes=payload.notes,
        is_active=True,
    )
    db.add(sup)
    db.flush()
    record_audit_event(
        db,
        action="SUPPLIER_CREATED",
        entity_type="supplier",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=sup.id,
        request_id=_req_id(request),
        after_state={"code": sup.code, "company_name": sup.company_name},
    )
    db.commit()
    return _party_dto(sup)


@router.patch("/suppliers/{supplier_id}", response_model=PartyDTO)
def update_supplier(
    supplier_id: uuid.UUID,
    payload: PartyUpdate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("suppliers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PartyDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    sup = db.scalar(
        select(Supplier)
        .where(Supplier.org_id == org_id, Supplier.id == supplier_id)
        .with_for_update()
    )
    if sup is None:
        raise AuthError(404, "SUPPLIER_NOT_FOUND", "Supplier not found.")
    if sup.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "Supplier was updated by another user. Reload.")

    before = {"company_name": sup.company_name, "is_active": sup.is_active}
    for field in (
        "company_name",
        "contact_person",
        "contact_email",
        "contact_phone",
        "address",
        "city",
        "state",
        "postal_code",
        "country",
        "external_reference",
        "notes",
        "is_active",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(sup, field, val.strip() if isinstance(val, str) else val)
    if payload.gstin is not None:
        sup.gstin = payload.gstin.strip().upper() or None
    sup.version += 1

    record_audit_event(
        db,
        action="SUPPLIER_UPDATED",
        entity_type="supplier",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=sup.id,
        request_id=_req_id(request),
        before_state=before,
        after_state={"company_name": sup.company_name, "is_active": sup.is_active},
    )
    db.commit()
    return _party_dto(sup)


# ---- Customers ----


@router.get("/customers", response_model=PageResponse[PartyDTO])
def list_customers(
    search: str = Query(default=""),
    active_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("customers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[PartyDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(Customer).where(Customer.org_id == org_id)
    if active_only:
        q = q.where(Customer.is_active.is_(True))
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(or_(Customer.code.ilike(pat), Customer.company_name.ilike(pat)))
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(
        q.order_by(Customer.company_name.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return PageResponse(
        items=[_party_dto(r) for r in rows], total=total, page=page, page_size=page_size
    )


@router.post("/customers", response_model=PartyDTO, status_code=201)
def create_customer(
    payload: PartyCreate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("customers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PartyDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    code = allocate_code(db, org_id=org_id, entity_key="customer")
    cust = Customer(
        org_id=org_id,
        code=code,
        company_name=payload.company_name.strip(),
        contact_person=payload.contact_person,
        contact_email=payload.contact_email,
        contact_phone=payload.contact_phone,
        address=payload.address,
        city=payload.city,
        state=payload.state,
        postal_code=payload.postal_code,
        country=payload.country.strip() or "India",
        gstin=payload.gstin.strip().upper() if payload.gstin else None,
        external_reference=payload.external_reference,
        notes=payload.notes,
        is_active=True,
    )
    db.add(cust)
    db.flush()
    record_audit_event(
        db,
        action="CUSTOMER_CREATED",
        entity_type="customer",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=cust.id,
        request_id=_req_id(request),
        after_state={"code": cust.code, "company_name": cust.company_name},
    )
    db.commit()
    return _party_dto(cust)


@router.patch("/customers/{customer_id}", response_model=PartyDTO)
def update_customer(
    customer_id: uuid.UUID,
    payload: PartyUpdate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("customers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PartyDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    cust = db.scalar(
        select(Customer)
        .where(Customer.org_id == org_id, Customer.id == customer_id)
        .with_for_update()
    )
    if cust is None:
        raise AuthError(404, "CUSTOMER_NOT_FOUND", "Customer not found.")
    if cust.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "Customer was updated by another user. Reload.")

    before = {"company_name": cust.company_name, "is_active": cust.is_active}
    for field in (
        "company_name",
        "contact_person",
        "contact_email",
        "contact_phone",
        "address",
        "city",
        "state",
        "postal_code",
        "country",
        "external_reference",
        "notes",
        "is_active",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(cust, field, val.strip() if isinstance(val, str) else val)
    if payload.gstin is not None:
        cust.gstin = payload.gstin.strip().upper() or None
    cust.version += 1

    record_audit_event(
        db,
        action="CUSTOMER_UPDATED",
        entity_type="customer",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=cust.id,
        request_id=_req_id(request),
        before_state=before,
        after_state={"company_name": cust.company_name, "is_active": cust.is_active},
    )
    db.commit()
    return _party_dto(cust)


# ---- Material Grades ----


@router.get("/grades", response_model=PageResponse[MaterialGradeDTO])
def list_grades(
    search: str = Query(default=""),
    material_family: str = Query(default=""),
    active_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("grades.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[MaterialGradeDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(MaterialGrade).where(MaterialGrade.org_id == org_id)
    if active_only:
        q = q.where(MaterialGrade.is_active.is_(True))
    if material_family.strip():
        q = q.where(MaterialGrade.material_family == material_family.strip().upper())
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                MaterialGrade.code.ilike(pat),
                MaterialGrade.grade_name.ilike(pat),
                MaterialGrade.specification_standard.ilike(pat),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(
        q.order_by(MaterialGrade.grade_name.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return PageResponse(
        items=[_grade_dto(r) for r in rows], total=total, page=page, page_size=page_size
    )


@router.post("/grades", response_model=MaterialGradeDTO, status_code=201)
def create_grade(
    payload: MaterialGradeCreate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("grades.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> MaterialGradeDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    code = allocate_code(db, org_id=org_id, entity_key="grade")
    grade = MaterialGrade(
        org_id=org_id,
        code=code,
        material_family=payload.material_family.strip().upper(),
        grade_name=payload.grade_name.strip(),
        specification_standard=payload.specification_standard,
        density_kg_m3=payload.density_kg_m3,
        density_source=payload.density_source,
        description=payload.description,
        is_active=True,
    )
    db.add(grade)
    db.flush()
    record_audit_event(
        db,
        action="MATERIAL_GRADE_CREATED",
        entity_type="material_grade",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=grade.id,
        request_id=_req_id(request),
        after_state={
            "code": grade.code,
            "grade_name": grade.grade_name,
            "density_kg_m3": str(grade.density_kg_m3),
        },
    )
    db.commit()
    return _grade_dto(grade)


@router.patch("/grades/{grade_id}", response_model=MaterialGradeDTO)
def update_grade(
    grade_id: uuid.UUID,
    payload: MaterialGradeUpdate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("grades.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> MaterialGradeDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    grade = db.scalar(
        select(MaterialGrade)
        .where(MaterialGrade.org_id == org_id, MaterialGrade.id == grade_id)
        .with_for_update()
    )
    if grade is None:
        raise AuthError(404, "GRADE_NOT_FOUND", "Material grade not found.")
    if grade.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "Material grade was updated concurrently. Reload.")

    before = {
        "grade_name": grade.grade_name,
        "density_kg_m3": str(grade.density_kg_m3),
        "is_active": grade.is_active,
    }
    if payload.material_family is not None:
        grade.material_family = payload.material_family.strip().upper()
    if payload.grade_name is not None:
        grade.grade_name = payload.grade_name.strip()
    if payload.specification_standard is not None:
        grade.specification_standard = payload.specification_standard.strip() or None
    if payload.density_kg_m3 is not None:
        grade.density_kg_m3 = payload.density_kg_m3
    if payload.density_source is not None:
        grade.density_source = payload.density_source.strip() or None
    if payload.description is not None:
        grade.description = payload.description.strip() or None
    if payload.is_active is not None:
        grade.is_active = payload.is_active
    grade.version += 1

    record_audit_event(
        db,
        action="MATERIAL_GRADE_UPDATED",
        entity_type="material_grade",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=grade.id,
        request_id=_req_id(request),
        before_state=before,
        after_state={
            "grade_name": grade.grade_name,
            "density_kg_m3": str(grade.density_kg_m3),
            "is_active": grade.is_active,
        },
    )
    db.commit()
    return _grade_dto(grade)


# ---- Warehouses ----


@router.get("/warehouses", response_model=PageResponse[WarehouseDTO])
def list_warehouses(
    search: str = Query(default=""),
    active_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("warehouses.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[WarehouseDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(Warehouse).where(Warehouse.org_id == org_id)
    if active_only:
        q = q.where(Warehouse.is_active.is_(True))
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(or_(Warehouse.code.ilike(pat), Warehouse.name.ilike(pat)))
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(
        q.order_by(Warehouse.name.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return PageResponse(
        items=[_warehouse_dto(r) for r in rows], total=total, page=page, page_size=page_size
    )


@router.post("/warehouses", response_model=WarehouseDTO, status_code=201)
def create_warehouse(
    payload: WarehouseCreate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("warehouses.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> WarehouseDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    code = allocate_code(db, org_id=org_id, entity_key="warehouse")
    wh = Warehouse(
        org_id=org_id,
        code=code,
        name=payload.name.strip(),
        address=payload.address,
        is_active=True,
    )
    db.add(wh)
    db.flush()
    record_audit_event(
        db,
        action="WAREHOUSE_CREATED",
        entity_type="warehouse",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=wh.id,
        request_id=_req_id(request),
        after_state={"code": wh.code, "name": wh.name},
    )
    db.commit()
    return _warehouse_dto(wh)


@router.patch("/warehouses/{warehouse_id}", response_model=WarehouseDTO)
def update_warehouse(
    warehouse_id: uuid.UUID,
    payload: WarehouseUpdate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("warehouses.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> WarehouseDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    wh = db.scalar(
        select(Warehouse)
        .where(Warehouse.org_id == org_id, Warehouse.id == warehouse_id)
        .with_for_update()
    )
    if wh is None:
        raise AuthError(404, "WAREHOUSE_NOT_FOUND", "Warehouse not found.")
    if wh.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "Warehouse was updated concurrently. Reload.")

    before = {"name": wh.name, "is_active": wh.is_active}
    if payload.name is not None:
        wh.name = payload.name.strip()
    if payload.address is not None:
        wh.address = payload.address.strip() or None
    if payload.is_active is not None:
        wh.is_active = payload.is_active
    wh.version += 1

    record_audit_event(
        db,
        action="WAREHOUSE_UPDATED",
        entity_type="warehouse",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=wh.id,
        request_id=_req_id(request),
        before_state=before,
        after_state={"name": wh.name, "is_active": wh.is_active},
    )
    db.commit()
    return _warehouse_dto(wh)


# ---- Storage Locations ----


@router.get("/locations", response_model=PageResponse[StorageLocationDTO])
def list_locations(
    warehouse_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    active_only: bool = Query(default=False),
    search: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: AuthContext = Depends(require_permission("warehouses.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[StorageLocationDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = (
        select(StorageLocation, Warehouse.name)
        .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
        .where(StorageLocation.org_id == org_id)
    )
    if warehouse_id is not None:
        q = q.where(StorageLocation.warehouse_id == warehouse_id)
    if active_only:
        q = q.where(StorageLocation.is_active.is_(True), Warehouse.is_active.is_(True))
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                StorageLocation.code.ilike(pat),
                StorageLocation.name.ilike(pat),
                StorageLocation.rack_code.ilike(pat),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.execute(
        q.order_by(StorageLocation.code.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return PageResponse(
        items=[_location_dto(loc, wh_name) for loc, wh_name in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/locations", response_model=StorageLocationDTO, status_code=201)
def create_location(
    payload: StorageLocationCreate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("warehouses.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> StorageLocationDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    wh = db.scalar(
        select(Warehouse).where(Warehouse.org_id == org_id, Warehouse.id == payload.warehouse_id)
    )
    if wh is None:
        raise AuthError(404, "WAREHOUSE_NOT_FOUND", "Warehouse not found.")
    if payload.parent_location_id is not None:
        parent = db.scalar(
            select(StorageLocation).where(
                StorageLocation.org_id == org_id,
                StorageLocation.id == payload.parent_location_id,
                StorageLocation.warehouse_id == wh.id,
            )
        )
        if parent is None or not parent.is_active:
            raise AuthError(
                400,
                "INVALID_PARENT_LOCATION",
                "Parent location must be active and exist in the same warehouse.",
            )

    code = allocate_code(db, org_id=org_id, entity_key="location")
    loc = StorageLocation(
        org_id=org_id,
        warehouse_id=wh.id,
        parent_location_id=payload.parent_location_id,
        code=code,
        name=payload.name.strip(),
        location_type=payload.location_type.strip().upper(),
        rack_code=payload.rack_code,
        bin_code=payload.bin_code,
        description=payload.description,
        capacity_qty=payload.capacity_qty,
        capacity_unit=payload.capacity_unit.strip() if payload.capacity_unit else None,
        is_active=True,
    )
    db.add(loc)
    db.flush()
    record_audit_event(
        db,
        action="STORAGE_LOCATION_CREATED",
        entity_type="storage_location",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=loc.id,
        request_id=_req_id(request),
        after_state={"code": loc.code, "warehouse_id": str(wh.id), "type": loc.location_type},
    )
    db.commit()
    return _location_dto(loc, wh.name)


@router.patch("/locations/{location_id}", response_model=StorageLocationDTO)
def update_location(
    location_id: uuid.UUID,
    payload: StorageLocationUpdate,
    request: Request,
    ctx: AuthContext = Depends(require_permission("warehouses.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> StorageLocationDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    loc = db.scalar(
        select(StorageLocation)
        .where(StorageLocation.org_id == org_id, StorageLocation.id == location_id)
        .with_for_update()
    )
    if loc is None:
        raise AuthError(404, "LOCATION_NOT_FOUND", "Storage location not found.")
    if loc.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "Location was updated concurrently. Reload.")

    if "parent_location_id" in payload.model_fields_set:
        if payload.parent_location_id is None:
            loc.parent_location_id = None
        else:
            parent_loc = db.scalar(
                select(StorageLocation).where(
                    StorageLocation.org_id == org_id,
                    StorageLocation.id == payload.parent_location_id,
                )
            )
            if parent_loc is None:
                raise AuthError(404, "LOCATION_NOT_FOUND", "Parent storage location not found.")
            if not parent_loc.is_active:
                raise AuthError(
                    422, "INACTIVE_PARENT_LOCATION", "Parent storage location is inactive."
                )
            if parent_loc.warehouse_id != loc.warehouse_id:
                raise AuthError(
                    422,
                    "CROSS_WAREHOUSE_PARENT",
                    "Parent storage location must belong to the same warehouse.",
                )
            _check_location_cycle(db, org_id, loc.id, payload.parent_location_id)
            loc.parent_location_id = payload.parent_location_id
    if payload.name is not None:
        loc.name = payload.name.strip()
    if payload.location_type is not None:
        loc.location_type = payload.location_type.strip().upper()
    if payload.rack_code is not None:
        loc.rack_code = payload.rack_code.strip() or None
    if payload.bin_code is not None:
        loc.bin_code = payload.bin_code.strip() or None
    if payload.description is not None:
        loc.description = payload.description.strip() or None
    if payload.capacity_qty is not None:
        loc.capacity_qty = payload.capacity_qty
    if payload.capacity_unit is not None:
        loc.capacity_unit = payload.capacity_unit.strip() or None
    if payload.is_active is not None:
        loc.is_active = payload.is_active
    loc.version += 1

    wh_name = db.scalar(
        select(Warehouse.name).where(Warehouse.org_id == org_id, Warehouse.id == loc.warehouse_id)
    )
    record_audit_event(
        db,
        action="STORAGE_LOCATION_UPDATED",
        entity_type="storage_location",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=loc.id,
        request_id=_req_id(request),
        after_state={"code": loc.code, "is_active": loc.is_active},
    )
    db.commit()
    return _location_dto(loc, wh_name)


from decimal import Decimal, InvalidOperation  # noqa: E402
from typing import Any, Literal  # noqa: E402

from pydantic import BaseModel, Field  # noqa: E402

_ALLOWED_FAMILIES = {
    "CARBON_STEEL",
    "MILD_STEEL",
    "STAINLESS_STEEL",
    "ALLOY_STEEL",
    "ALUMINIUM",
    "COPPER",
    "BRASS",
    "OTHER",
}


class MasterImportRequest(BaseModel):
    entity_type: Literal["suppliers", "customers", "grades"]
    dry_run: bool = True
    rows: list[dict[str, str]] = Field(..., min_length=1, max_length=500)


@router.post("/import-csv")
def import_master_csv(
    payload: MasterImportRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("settings.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Validate, detect duplicates, and transactionally import suppliers, customers, or grades.

    Never silently overwrites existing master records. Duplicate names are skipped and reported.
    When dry_run=False and error_count > 0, no rows are written (atomic rollback).
    """
    assert ctx.organization is not None
    org_id = ctx.organization.id
    errors: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    ready: list[dict[str, Any]] = []
    seen_in_file: set[str] = set()

    if payload.entity_type in {"suppliers", "customers"}:
        model = Supplier if payload.entity_type == "suppliers" else Customer
        seq_key = "supplier" if payload.entity_type == "suppliers" else "customer"
        existing_names = {
            str(n).strip().lower()
            for n in db.scalars(select(model.company_name).where(model.org_id == org_id)).all()
        }
        for idx, row in enumerate(payload.rows, start=1):
            name = str(row.get("company_name") or "").strip()
            if not name:
                errors.append({"row": idx, "error": "Missing required company_name."})
                continue
            key = name.lower()
            if key in existing_names or key in seen_in_file:
                skipped.append({"row": idx, "name": name, "reason": "Duplicate company_name (preserved existing)."})
                continue
            seen_in_file.add(key)
            ready.append(
                {
                    "company_name": name,
                    "contact_person": str(row.get("contact_person") or "").strip() or None,
                    "contact_email": str(row.get("contact_email") or "").strip() or None,
                    "contact_phone": str(row.get("contact_phone") or "").strip() or None,
                    "gstin": str(row.get("gstin") or "").strip() or None,
                    "city": str(row.get("city") or "").strip() or None,
                    "state": str(row.get("state") or "").strip() or None,
                    "country": str(row.get("country") or "India").strip() or "India",
                }
            )
        imported_codes: list[str] = []
        if not payload.dry_run and not errors and ready:
            for item in ready:
                code = allocate_code(db, org_id=org_id, entity_key=seq_key)
                obj = model(
                    org_id=org_id,
                    code=code,
                    company_name=item["company_name"],
                    contact_person=item["contact_person"],
                    contact_email=item["contact_email"],
                    contact_phone=item["contact_phone"],
                    gstin=item["gstin"],
                    city=item["city"],
                    state=item["state"],
                    country=item["country"],
                    is_active=True,
                )
                db.add(obj)
                imported_codes.append(code)
            record_audit_event(
                db,
                action="MASTER_CSV_IMPORT",
                entity_type=payload.entity_type,
                org_id=org_id,
                actor_user_id=ctx.user.id,
                request_id=_req_id(request),
                after_state={"imported": len(imported_codes), "skipped": len(skipped)},
            )
            db.commit()
    else:
        existing_grades = {
            str(n).strip().lower()
            for n in db.scalars(select(MaterialGrade.grade_name).where(MaterialGrade.org_id == org_id)).all()
        }
        for idx, row in enumerate(payload.rows, start=1):
            gname = str(row.get("grade_name") or "").strip()
            fam = str(row.get("material_family") or "MILD_STEEL").strip().upper()
            dens_raw = str(row.get("density_kg_m3") or "").strip()
            if not gname:
                errors.append({"row": idx, "error": "Missing required grade_name."})
                continue
            if fam not in _ALLOWED_FAMILIES:
                errors.append({"row": idx, "error": f"Invalid material_family '{fam}'."})
                continue
            try:
                dens = Decimal(dens_raw)
                if dens <= 0:
                    raise InvalidOperation()
            except (InvalidOperation, ValueError):
                errors.append({"row": idx, "error": f"Invalid positive density_kg_m3 '{dens_raw}'."})
                continue
            key = gname.lower()
            if key in existing_grades or key in seen_in_file:
                skipped.append({"row": idx, "name": gname, "reason": "Duplicate grade_name (preserved existing)."})
                continue
            seen_in_file.add(key)
            ready.append(
                {
                    "grade_name": gname,
                    "material_family": fam,
                    "density_kg_m3": str(dens),
                    "specification_standard": str(row.get("specification_standard") or "").strip() or None,
                }
            )
        imported_codes = []
        if not payload.dry_run and not errors and ready:
            for item in ready:
                code = allocate_code(db, org_id=org_id, entity_key="grade")
                db.add(
                    MaterialGrade(
                        org_id=org_id,
                        code=code,
                        grade_name=item["grade_name"],
                        material_family=item["material_family"],
                        density_kg_m3=Decimal(item["density_kg_m3"]),
                        specification_standard=item["specification_standard"],
                        is_active=True,
                    )
                )
                imported_codes.append(code)
            record_audit_event(
                db,
                action="MASTER_CSV_IMPORT",
                entity_type="grades",
                org_id=org_id,
                actor_user_id=ctx.user.id,
                request_id=_req_id(request),
                after_state={"imported": len(imported_codes), "skipped": len(skipped)},
            )
            db.commit()

    return {
        "entity_type": payload.entity_type,
        "dry_run": payload.dry_run,
        "committed": (not payload.dry_run and not errors and len(ready) > 0),
        "ready_count": len(ready),
        "imported_count": len(imported_codes),
        "imported_codes": imported_codes,
        "skipped_count": len(skipped),
        "skipped": skipped,
        "error_count": len(errors),
        "errors": errors,
        "preview": ready[:10],
    }
