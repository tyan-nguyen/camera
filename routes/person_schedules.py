import re
import unicodedata
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from auth_utils import get_current_user, require_roles
from database import get_db
from models import (
    Camera,
    PersonMonitoringEvent,
    PersonMonitoringEventType,
    User,
    UserRoleEnum,
)
from person_schedule_manager import person_schedule_manager
from schemas import (
    PersonEventTypeCreate,
    PersonEventTypeResponse,
    PersonEventTypeUpdate,
    PersonMonitoringEventCreate,
    PersonMonitoringEventResponse,
    PersonMonitoringEventUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["Person Monitoring Schedules"])

admin_only = require_roles([UserRoleEnum.ADMIN.value])


def _slugify_code(text: str) -> str:
    """Chuyển tên tiếng Việt sang mã CODE viết hoa không dấu."""
    normalized = unicodedata.normalize("NFD", text or "")
    no_accent = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    no_accent = no_accent.replace("đ", "d").replace("Đ", "D")
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", no_accent).strip("_").upper()
    return cleaned[:50] or "SU_KIEN"


def _compute_event_status(ev: PersonMonitoringEvent, now: Optional[datetime] = None) -> str:
    if not ev.is_active:
        return "disabled"
    ref = now or datetime.now()
    if ev.start_time <= ref <= ev.end_time:
        return "active"
    if ref < ev.start_time:
        return "upcoming"
    return "expired"


def _build_event_type_response(
    et: PersonMonitoringEventType,
    now: Optional[datetime] = None,
) -> PersonEventTypeResponse:
    ref = now or datetime.now()
    events = et.events or []
    active_cnt = sum(
        1 for ev in events if ev.is_active and et.is_active and ev.start_time <= ref <= ev.end_time
    )
    return PersonEventTypeResponse(
        id=et.id,
        code=et.code,
        name=et.name,
        description=et.description,
        color=et.color or "amber",
        is_active=bool(et.is_active),
        events_count=len(events),
        active_events_count=active_cnt,
        cameras_count=len(et.cameras or []),
        created_at=et.created_at,
        updated_at=et.updated_at,
    )


def _build_monitoring_event_response(
    ev: PersonMonitoringEvent,
    now: Optional[datetime] = None,
) -> PersonMonitoringEventResponse:
    et = ev.event_type
    return PersonMonitoringEventResponse(
        id=ev.id,
        event_type_id=ev.event_type_id,
        event_type_name=et.name if et else None,
        event_type_color=(et.color or "amber") if et else "amber",
        title=ev.title,
        summary=ev.summary,
        start_time=ev.start_time,
        end_time=ev.end_time,
        note=ev.note,
        is_active=bool(ev.is_active),
        status=_compute_event_status(ev, now=now),
        created_by=ev.created_by,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    )


# ==========================================
# 1. CRUD LOẠI SỰ KIỆN GIÁM SÁT
# ==========================================
@router.get("/person-event-types", response_model=List[PersonEventTypeResponse])
def list_person_event_types(
    include_inactive: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(PersonMonitoringEventType)
    if not include_inactive:
        query = query.filter(PersonMonitoringEventType.is_active == True)
    items = query.order_by(PersonMonitoringEventType.id.asc()).all()
    now = datetime.now()
    return [_build_event_type_response(et, now=now) for et in items]


@router.post("/person-event-types", response_model=PersonEventTypeResponse, status_code=status.HTTP_201_CREATED)
def create_person_event_type(
    payload: PersonEventTypeCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(admin_only),
):
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Tên loại sự kiện không được để trống.")

    base_code = _slugify_code(payload.code.strip() if payload.code else name)
    code = base_code
    suffix = 1
    while db.query(PersonMonitoringEventType).filter(PersonMonitoringEventType.code == code).first():
        suffix += 1
        code = f"{base_code[:44]}_{suffix}"

    et = PersonMonitoringEventType(
        code=code,
        name=name,
        description=(payload.description or "").strip() or None,
        color=(payload.color or "amber").strip() or "amber",
        is_active=bool(payload.is_active),
    )
    db.add(et)
    db.commit()
    db.refresh(et)
    person_schedule_manager.reload_from_db()
    return _build_event_type_response(et)


@router.put("/person-event-types/{event_type_id}", response_model=PersonEventTypeResponse)
def update_person_event_type(
    event_type_id: int,
    payload: PersonEventTypeUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(admin_only),
):
    et = db.query(PersonMonitoringEventType).filter(PersonMonitoringEventType.id == event_type_id).first()
    if not et:
        raise HTTPException(status_code=404, detail="Không tìm thấy loại sự kiện.")

    if payload.name is not None:
        clean_name = payload.name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Tên loại sự kiện không được để trống.")
        et.name = clean_name
    if payload.code is not None and payload.code.strip():
        new_code = _slugify_code(payload.code.strip())
        dup = (
            db.query(PersonMonitoringEventType)
            .filter(PersonMonitoringEventType.code == new_code, PersonMonitoringEventType.id != event_type_id)
            .first()
        )
        if dup:
            raise HTTPException(status_code=400, detail=f"Mã loại sự kiện '{new_code}' đã tồn tại.")
        et.code = new_code
    if payload.description is not None:
        et.description = payload.description.strip() or None
    if payload.color is not None:
        et.color = payload.color.strip() or "amber"
    if payload.is_active is not None:
        et.is_active = bool(payload.is_active)

    db.commit()
    db.refresh(et)
    person_schedule_manager.reload_from_db()
    return _build_event_type_response(et)


@router.delete("/person-event-types/{event_type_id}")
def delete_person_event_type(
    event_type_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(admin_only),
):
    et = db.query(PersonMonitoringEventType).filter(PersonMonitoringEventType.id == event_type_id).first()
    if not et:
        raise HTTPException(status_code=404, detail="Không tìm thấy loại sự kiện.")

    # Gỡ liên kết trên các camera đang gán loại sự kiện này (tránh lỗi FK và cập nhật runtime)
    affected_cameras: List[Camera] = list(et.cameras or [])
    for cam in affected_cameras:
        cam.person_event_types = [c_et for c_et in cam.person_event_types if c_et.id != event_type_id]

    db.delete(et)
    db.commit()

    # Cập nhật runtime stream_manager cho các camera bị ảnh hưởng
    from routes.camera import stream_manager_ref
    if stream_manager_ref:
        for cam in affected_cameras:
            remaining_ids = [c_et.id for c_et in cam.person_event_types]
            stream_manager_ref.update_camera_person_event_types(cam.id, remaining_ids)

    person_schedule_manager.reload_from_db()
    return {"message": f"Đã xóa loại sự kiện '{et.name}' thành công."}


# ==========================================
# 2. CRUD DANH SÁCH SỰ KIỆN GIÁM SÁT
# ==========================================
@router.get("/person-monitoring-events", response_model=List[PersonMonitoringEventResponse])
def list_person_monitoring_events(
    event_type_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(PersonMonitoringEvent)
    if event_type_id is not None:
        query = query.filter(PersonMonitoringEvent.event_type_id == event_type_id)
    if search and search.strip():
        kw = f"%{search.strip()}%"
        query = query.filter(
            (PersonMonitoringEvent.title.ilike(kw))
            | (PersonMonitoringEvent.summary.ilike(kw))
            | (PersonMonitoringEvent.note.ilike(kw))
        )

    events = query.order_by(PersonMonitoringEvent.start_time.desc(), PersonMonitoringEvent.id.desc()).all()
    now = datetime.now()
    result = [_build_monitoring_event_response(ev, now=now) for ev in events]

    if status_filter and status_filter.lower() not in ("all", ""):
        target_status = status_filter.lower().strip()
        result = [item for item in result if item.status == target_status]
    return result


@router.post("/person-monitoring-events", response_model=PersonMonitoringEventResponse, status_code=status.HTTP_201_CREATED)
def create_person_monitoring_event(
    payload: PersonMonitoringEventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(admin_only),
):
    et = db.query(PersonMonitoringEventType).filter(PersonMonitoringEventType.id == payload.event_type_id).first()
    if not et:
        raise HTTPException(status_code=404, detail="Không tìm thấy loại sự kiện đã chọn.")

    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Tên sự kiện không được để trống.")

    if payload.start_time >= payload.end_time:
        raise HTTPException(status_code=400, detail="Thời gian kết thúc phải lớn hơn thời gian bắt đầu.")

    ev = PersonMonitoringEvent(
        event_type_id=payload.event_type_id,
        title=title,
        summary=(payload.summary or "").strip() or None,
        start_time=payload.start_time,
        end_time=payload.end_time,
        note=(payload.note or "").strip() or None,
        is_active=bool(payload.is_active),
        created_by=current_user.username,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    person_schedule_manager.reload_from_db()
    return _build_monitoring_event_response(ev)


@router.put("/person-monitoring-events/{event_id}", response_model=PersonMonitoringEventResponse)
def update_person_monitoring_event(
    event_id: int,
    payload: PersonMonitoringEventUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(admin_only),
):
    ev = db.query(PersonMonitoringEvent).filter(PersonMonitoringEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện giám sát.")

    if payload.event_type_id is not None:
        et = db.query(PersonMonitoringEventType).filter(PersonMonitoringEventType.id == payload.event_type_id).first()
        if not et:
            raise HTTPException(status_code=404, detail="Không tìm thấy loại sự kiện đã chọn.")
        ev.event_type_id = payload.event_type_id

    if payload.title is not None:
        clean_title = payload.title.strip()
        if not clean_title:
            raise HTTPException(status_code=400, detail="Tên sự kiện không được để trống.")
        ev.title = clean_title

    if payload.summary is not None:
        ev.summary = payload.summary.strip() or None
    if payload.note is not None:
        ev.note = payload.note.strip() or None
    if payload.start_time is not None:
        ev.start_time = payload.start_time
    if payload.end_time is not None:
        ev.end_time = payload.end_time
    if payload.is_active is not None:
        ev.is_active = bool(payload.is_active)

    if ev.start_time >= ev.end_time:
        raise HTTPException(status_code=400, detail="Thời gian kết thúc phải lớn hơn thời gian bắt đầu.")

    db.commit()
    db.refresh(ev)
    person_schedule_manager.reload_from_db()
    return _build_monitoring_event_response(ev)


@router.delete("/person-monitoring-events/{event_id}")
def delete_person_monitoring_event(
    event_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(admin_only),
):
    ev = db.query(PersonMonitoringEvent).filter(PersonMonitoringEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện giám sát.")
    title = ev.title
    db.delete(ev)
    db.commit()
    person_schedule_manager.reload_from_db()
    return {"message": f"Đã xóa sự kiện '{title}' thành công."}
