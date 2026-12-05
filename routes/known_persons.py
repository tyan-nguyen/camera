import json
import logging
import os
import time
from datetime import datetime
from typing import List, Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from PIL import Image
from sqlalchemy.orm import Session

from auth_utils import get_current_user, require_roles
from config import settings
from database import get_db
from face_recognition_service import MAX_FACES_PER_PERSON, face_recognition_service
from models import KnownPerson, KnownPersonFace, PersonAppearanceCache, PersonLog, User, UserRoleEnum
from schemas import (
    KnownPersonCreate,
    KnownPersonFaceResponse,
    KnownPersonResponse,
    KnownPersonUpdate,
    TrainFromLogsRequest,
    TrainFromLogsResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/known-persons", tags=["Known Persons & Face Recognition"])

manager_or_admin = require_roles([UserRoleEnum.ADMIN.value, UserRoleEnum.QUAN_LY.value])


def _save_bgr_webp(bgr_img: np.ndarray, abs_path: str, quality: int = 90) -> None:
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    rgb = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2RGB)
    Image.fromarray(rgb).save(abs_path, format="WEBP", quality=quality)


def _load_bgr_image(abs_path: str) -> Optional[np.ndarray]:
    if not abs_path or not os.path.exists(abs_path):
        return None
    try:
        pil_img = Image.open(abs_path).convert("RGB")
        return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    except Exception:
        return cv2.imread(abs_path)


def _to_face_url(rel_path: Optional[str]) -> Optional[str]:
    if not rel_path:
        return None
    clean = str(rel_path).replace("\\", "/").lstrip("/")
    if clean.startswith("static/"):
        return f"/{clean}"
    return f"/static/faces/{clean}"


def _build_person_response(person: KnownPerson, now: Optional[datetime] = None) -> KnownPersonResponse:
    ref = now or datetime.now()
    faces = sorted(list(person.faces or []), key=lambda f: f.id, reverse=True)
    active_app_cnt = sum(1 for c in (person.appearance_caches or []) if c.expires_at > ref)
    return KnownPersonResponse(
        id=person.id,
        person_code=person.person_code,
        full_name=person.full_name,
        department=person.department,
        group_type=person.group_type or "STAFF",
        custom_voice_text=person.custom_voice_text,
        note=person.note,
        is_active=bool(person.is_active),
        avatar_path=_to_face_url(person.avatar_path),
        faces_count=len(faces),
        appearance_cache_count=active_app_cnt,
        faces=[
            KnownPersonFaceResponse(
                id=f.id,
                person_id=f.person_id,
                image_path=_to_face_url(f.image_path) or "",
                face_score=float(f.face_score or 0.0),
                source=f.source or "upload",
                source_log_id=f.source_log_id,
                created_at=f.created_at,
            )
            for f in faces
        ],
        created_at=person.created_at,
        updated_at=person.updated_at,
    )


def _trim_excess_faces(db: Session, person: KnownPerson) -> None:
    faces = (
        db.query(KnownPersonFace)
        .filter(KnownPersonFace.person_id == person.id)
        .order_by(KnownPersonFace.created_at.desc(), KnownPersonFace.id.desc())
        .all()
    )
    if len(faces) <= MAX_FACES_PER_PERSON:
        return
    for old_face in faces[MAX_FACES_PER_PERSON:]:
        abs_p = os.path.join(settings.FACES_DIR, old_face.image_path)
        if os.path.exists(abs_p):
            try:
                os.remove(abs_p)
            except Exception:
                pass
        db.delete(old_face)


@router.get("", response_model=List[KnownPersonResponse])
def list_known_persons(
    search: Optional[str] = Query(None),
    group_type: Optional[str] = Query(None),
    include_inactive: bool = Query(True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(KnownPerson)
    if not include_inactive:
        query = query.filter(KnownPerson.is_active == True)
    if group_type and group_type.upper() not in ("", "ALL"):
        query = query.filter(KnownPerson.group_type == group_type.upper().strip())
    if search and search.strip():
        kw = f"%{search.strip()}%"
        query = query.filter(
            (KnownPerson.full_name.ilike(kw))
            | (KnownPerson.person_code.ilike(kw))
            | (KnownPerson.department.ilike(kw))
        )
    items = query.order_by(KnownPerson.id.desc()).all()
    now = datetime.now()
    return [_build_person_response(p, now=now) for p in items]


@router.post("", response_model=KnownPersonResponse, status_code=status.HTTP_201_CREATED)
def create_known_person(
    payload: KnownPersonCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(manager_or_admin),
):
    full_name = (payload.full_name or "").strip()
    if not full_name:
        raise HTTPException(status_code=400, detail="Họ tên không được để trống.")

    code = (payload.person_code or "").strip() or None
    if code:
        dup = db.query(KnownPerson).filter(KnownPerson.person_code == code).first()
        if dup:
            raise HTTPException(status_code=400, detail=f"Mã nhân sự '{code}' đã tồn tại.")

    person = KnownPerson(
        person_code=code,
        full_name=full_name,
        department=(payload.department or "").strip() or None,
        group_type=(payload.group_type or "STAFF").strip().upper(),
        custom_voice_text=(payload.custom_voice_text or "").strip() or None,
        note=(payload.note or "").strip() or None,
        is_active=bool(payload.is_active),
    )
    db.add(person)
    db.commit()
    db.refresh(person)
    face_recognition_service.reload_embeddings()
    return _build_person_response(person)


@router.put("/{person_id}", response_model=KnownPersonResponse)
def update_known_person(
    person_id: int,
    payload: KnownPersonUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(manager_or_admin),
):
    person = db.query(KnownPerson).filter(KnownPerson.id == person_id).first()
    if not person:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ người này.")

    if payload.full_name is not None:
        clean_name = payload.full_name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Họ tên không được để trống.")
        person.full_name = clean_name
    if "person_code" in payload.model_fields_set:
        new_code = (payload.person_code or "").strip() or None
        if new_code:
            dup = db.query(KnownPerson).filter(KnownPerson.person_code == new_code, KnownPerson.id != person_id).first()
            if dup:
                raise HTTPException(status_code=400, detail=f"Mã nhân sự '{new_code}' đã tồn tại.")
        person.person_code = new_code
    if "department" in payload.model_fields_set:
        person.department = (payload.department or "").strip() or None
    if payload.group_type is not None:
        person.group_type = payload.group_type.strip().upper() or "STAFF"
    if "custom_voice_text" in payload.model_fields_set:
        person.custom_voice_text = (payload.custom_voice_text or "").strip() or None
    if "note" in payload.model_fields_set:
        person.note = (payload.note or "").strip() or None
    if payload.is_active is not None:
        person.is_active = bool(payload.is_active)

    db.commit()
    db.refresh(person)
    face_recognition_service.reload_embeddings()
    return _build_person_response(person)


@router.delete("/{person_id}")
def delete_known_person(
    person_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(manager_or_admin),
):
    person = db.query(KnownPerson).filter(KnownPerson.id == person_id).first()
    if not person:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ người này.")
    name = person.full_name
    for f in (person.faces or []):
        abs_p = os.path.join(settings.FACES_DIR, f.image_path)
        if os.path.exists(abs_p):
            try:
                os.remove(abs_p)
            except Exception:
                pass
    db.delete(person)
    db.commit()
    face_recognition_service.reload_embeddings()
    return {"message": f"Đã xóa hồ sơ '{name}' và toàn bộ mẫu khuôn mặt."}


@router.post("/{person_id}/faces", response_model=KnownPersonResponse)
async def upload_person_faces(
    person_id: int,
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(manager_or_admin),
):
    person = db.query(KnownPerson).filter(KnownPerson.id == person_id).first()
    if not person:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ người này.")

    added = 0
    errors = []
    for idx, uf in enumerate(files):
        raw_bytes = await uf.read()
        arr = np.frombuffer(raw_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None or bgr.size == 0:
            errors.append(f"{uf.filename}: file ảnh không hợp lệ")
            continue
        info = face_recognition_service.extract_face_and_embedding(bgr, sensitive=True)
        if not info:
            errors.append(f"{uf.filename}: không phát hiện được khuôn mặt rõ nét")
            continue

        rel_path = f"{person.id}/{int(time.time() * 1000)}_{idx}.webp"
        abs_path = os.path.join(settings.FACES_DIR, rel_path)
        _save_bgr_webp(info["face_crop"], abs_path, quality=92)

        face_row = KnownPersonFace(
            person_id=person.id,
            image_path=rel_path,
            embedding_json=json.dumps([round(float(x), 6) for x in info["embedding"].tolist()]),
            face_score=float(info["face_score"]),
            source="upload",
        )
        db.add(face_row)
        if not person.avatar_path:
            person.avatar_path = rel_path
        added += 1

    if added == 0:
        raise HTTPException(
            status_code=400,
            detail="Không thêm được ảnh khuôn mặt nào: " + ("; ".join(errors) if errors else "ảnh không có khuôn mặt rõ"),
        )

    db.flush()
    _trim_excess_faces(db, person)
    db.commit()
    db.refresh(person)
    face_recognition_service.reload_embeddings()
    return _build_person_response(person)


@router.delete("/{person_id}/faces/{face_id}")
def delete_person_face(
    person_id: int,
    face_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(manager_or_admin),
):
    face = (
        db.query(KnownPersonFace)
        .filter(KnownPersonFace.id == face_id, KnownPersonFace.person_id == person_id)
        .first()
    )
    if not face:
        raise HTTPException(status_code=404, detail="Không tìm thấy mẫu khuôn mặt.")
    person = db.query(KnownPerson).filter(KnownPerson.id == person_id).first()
    abs_p = os.path.join(settings.FACES_DIR, face.image_path)
    if os.path.exists(abs_p):
        try:
            os.remove(abs_p)
        except Exception:
            pass
    was_avatar = person and person.avatar_path == face.image_path
    db.delete(face)
    db.flush()
    if was_avatar and person:
        remaining = db.query(KnownPersonFace).filter(KnownPersonFace.person_id == person_id).first()
        person.avatar_path = remaining.image_path if remaining else None
    db.commit()
    face_recognition_service.reload_embeddings()
    return {"message": "Đã xóa mẫu khuôn mặt."}


@router.post("/train-from-logs", response_model=TrainFromLogsResponse)
def train_person_from_logs(
    payload: TrainFromLogsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(manager_or_admin),
):
    """
    Gán tên (chọn từ danh sách hoặc gõ tên mới) cho một hoặc nhiều ảnh lịch sử chưa nhận dạng,
    đồng thời trích xuất mẫu khuôn mặt (nếu thấy mặt) và học đặc trưng trang phục trong ca để nhận diện các lần sau.
    """
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 sự kiện ảnh để gán tên.")

    created_new = False
    person: Optional[KnownPerson] = None

    if payload.person_id:
        person = db.query(KnownPerson).filter(KnownPerson.id == payload.person_id).first()
        if not person:
            raise HTTPException(status_code=404, detail="Không tìm thấy người đã chọn trong danh bạ.")
    else:
        new_name = (payload.new_person_name or "").strip()
        if not new_name:
            raise HTTPException(status_code=400, detail="Vui lòng chọn người từ danh sách hoặc nhập Họ tên mới.")
        code = (payload.person_code or "").strip() or None
        if code:
            person = db.query(KnownPerson).filter(KnownPerson.person_code == code).first()
        if not person:
            person = KnownPerson(
                person_code=code,
                full_name=new_name,
                department=(payload.department or "").strip() or None,
                group_type=(payload.group_type or "STAFF").strip().upper(),
                custom_voice_text=(payload.custom_voice_text or "").strip() or None,
                is_active=True,
            )
            db.add(person)
            db.flush()
            created_new = True

    logs = db.query(PersonLog).filter(PersonLog.id.in_(payload.log_ids)).all()
    if not logs:
        raise HTTPException(status_code=404, detail="Không tìm thấy các sự kiện ảnh đã chọn.")

    faces_trained = 0
    appearance_cached = 0
    logs_updated = 0

    for idx, log_item in enumerate(logs):
        crop_abs = os.path.join(settings.CAPTURES_DIR, log_item.image_crop_path)
        full_abs = os.path.join(settings.CAPTURES_DIR, log_item.image_full_path)
        crop_bgr = _load_bgr_image(crop_abs)
        if crop_bgr is None or crop_bgr.size == 0:
            crop_bgr = _load_bgr_image(full_abs)

        extracted_face_rel: Optional[str] = None
        if crop_bgr is not None and crop_bgr.size > 0:
            # 1. Deep Re-detect trích xuất khuôn mặt (hỗ trợ góc cao / tối sáng)
            info = face_recognition_service.extract_face_and_embedding(crop_bgr, sensitive=True)
            if info:
                rel_path = f"{person.id}/log_{log_item.id}_{int(time.time() * 1000)}_{idx}.webp"
                abs_path = os.path.join(settings.FACES_DIR, rel_path)
                _save_bgr_webp(info["face_crop"], abs_path, quality=92)

                db.add(
                    KnownPersonFace(
                        person_id=person.id,
                        image_path=rel_path,
                        embedding_json=json.dumps([round(float(x), 6) for x in info["embedding"].tolist()]),
                        face_score=float(info["face_score"]),
                        source="trained_from_log",
                        source_log_id=log_item.id,
                    )
                )
                if not person.avatar_path:
                    person.avatar_path = rel_path
                extracted_face_rel = f"/static/faces/{rel_path}"
                faces_trained += 1

            # 2. Học đặc trưng trang phục trong ca (kể cả ảnh quay lưng / khuất mặt)
            if face_recognition_service.learn_body_appearance(
                person_id=person.id,
                person_crop=crop_bgr,
                camera_id=log_item.camera_id,
                sample_image_path=log_item.image_crop_path,
                force=True,
            ):
                appearance_cached += 1

        if payload.update_existing_logs:
            log_item.known_person_id = person.id
            log_item.person_name = person.full_name
            log_item.person_code = person.person_code
            log_item.identify_method = "MANUAL"
            if extracted_face_rel and not log_item.image_face_path:
                log_item.image_face_path = extracted_face_rel
            logs_updated += 1

    db.flush()
    _trim_excess_faces(db, person)
    db.commit()
    face_recognition_service.reload_embeddings()

    if faces_trained > 0:
        msg = (
            f"Đã gán '{person.full_name}' và train thêm {faces_trained} mẫu khuôn mặt dài hạn "
            f"+ ghi nhớ {appearance_cached} mẫu trang phục trong ca!"
        )
    else:
        msg = (
            f"Đã gán '{person.full_name}' và ghi nhớ {appearance_cached} mẫu trang phục cho ca hôm nay "
            f"(ảnh quay lưng/không thấy rõ mặt nên không đưa vào mẫu khuôn mặt dài hạn)."
        )

    return TrainFromLogsResponse(
        person_id=person.id,
        full_name=person.full_name,
        person_code=person.person_code,
        created_new_person=created_new,
        faces_trained=faces_trained,
        appearance_cached=appearance_cached,
        logs_updated=logs_updated,
        message=msg,
    )
