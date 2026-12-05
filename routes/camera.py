import time
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Response, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from database import get_db, SessionLocal
from models import Camera, UserRoleEnum, ActionGroup, User, PersonMonitoringEventType, DEFAULT_ZONE_LABELS
from schemas import CameraCreate, CameraResponse, CameraUpdate, CameraReorderRequest
from auth_utils import require_roles, get_current_user_optional, get_current_user

router = APIRouter(prefix="/api/v1/cameras", tags=["Cameras"])

stream_manager_ref = None

def set_stream_manager(sm):
    global stream_manager_ref
    stream_manager_ref = sm

admin_only = require_roles([UserRoleEnum.ADMIN.value])

def _resolve_person_event_types(db: Session, event_type_ids: Optional[List[int]]) -> List[PersonMonitoringEventType]:
    if not event_type_ids:
        return []
    clean_ids = []
    seen = set()
    for raw_id in event_type_ids:
        try:
            eid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if eid > 0 and eid not in seen:
            seen.add(eid)
            clean_ids.append(eid)
    if not clean_ids:
        return []
    found = db.query(PersonMonitoringEventType).filter(PersonMonitoringEventType.id.in_(clean_ids)).all()
    found_map = {et.id: et for et in found}
    return [found_map[eid] for eid in clean_ids if eid in found_map]

def build_camera_response(cam: Camera) -> CameraResponse:
    ag_name = cam.action_group.name if cam.action_group else None
    ag_front_name = cam.action_group_front.name if getattr(cam, "action_group_front", None) else None
    ag_rear_name = cam.action_group_rear.name if getattr(cam, "action_group_rear", None) else None
    assigned_ets = list(getattr(cam, "person_event_types", None) or [])
    person_event_type_ids = [et.id for et in assigned_ets]
    person_event_types_data = [
        {"id": et.id, "code": et.code, "name": et.name, "color": et.color or "amber", "is_active": bool(et.is_active)}
        for et in assigned_ets
    ]
    return CameraResponse(
        id=cam.id,
        camera_name=cam.camera_name,
        camera_code=cam.camera_code,
        rtsp_url=cam.rtsp_url,
        target_fps=cam.target_fps,
        is_active=cam.is_active,
        is_recording=bool(cam.is_recording),
        display_order=cam.display_order if getattr(cam, "display_order", None) is not None else 0,
        zone_code=cam.zone_code or "TRUONGLAI",
        zone_name=cam.zone_name or "Trường Lái",
        camera_function=cam.camera_function or "ANPR",
        action_group_id=cam.action_group_id,
        action_group_name=ag_name,
        action_group_front_id=cam.action_group_front_id,
        action_group_front_name=ag_front_name,
        action_group_rear_id=cam.action_group_rear_id,
        action_group_rear_name=ag_rear_name,
        traffic_direction=cam.traffic_direction or "TWO_WAY",
        detection_zone=cam.detection_zone,
        webhook_events=cam.webhook_events or "CREATE,UPDATE",
        person_cooldown_seconds=cam.person_cooldown_seconds if getattr(cam, "person_cooldown_seconds", None) is not None else 15,
        person_alert_enabled=bool(cam.person_alert_enabled) if getattr(cam, "person_alert_enabled", None) is not None else True,
        person_in_direction=getattr(cam, "person_in_direction", None) or "TOP_TO_BOTTOM",
        person_direction_filter=getattr(cam, "person_direction_filter", None) or "BOTH",
        person_identify_enabled=bool(getattr(cam, "person_identify_enabled", False)),
        person_event_type_ids=person_event_type_ids,
        person_event_types=person_event_types_data,
        created_at=cam.created_at,
        updated_at=cam.updated_at
    )

def check_camera_access(camera_id: int, user: Optional[User]) -> bool:
    """Kiểm tra quyền truy cập camera của user. Bắt buộc đăng nhập; Admin toàn quyền; user/quan_ly/quan_sat chỉ camera được cấp."""
    if not user:
        return False
    if user.role == UserRoleEnum.ADMIN.value:
        return True
    allowed_ids = [c.id for c in user.allowed_cameras] if user.allowed_cameras else []
    return camera_id in allowed_ids

@router.get("", response_model=List[CameraResponse])
def get_all_cameras(
    request: Request,
    zone_code: Optional[str] = None,
    camera_function: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Lấy danh sách camera:
    - Tự động lọc theo phân quyền của User đang đăng nhập (Admin toàn quyền, User chỉ camera được cấp)
    - Hỗ trợ lọc theo Vùng (zone_code: TRUONGLAI, KHO_BAI...)
    - Hỗ trợ lọc theo Chức năng (camera_function: ANPR, SURVEILLANCE)
    """
    query = db.query(Camera)

    # 1. Phân quyền User
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        query = query.filter(Camera.id.in_(allowed_ids))

    # 2. Lọc theo vùng
    if zone_code and zone_code.strip() and zone_code.upper() != "ALL":
        query = query.filter(Camera.zone_code == zone_code.strip().upper())

    # 3. Lọc theo chức năng
    if camera_function and camera_function.strip() and camera_function.upper() != "ALL":
        query = query.filter(Camera.camera_function == camera_function.strip().upper())

    cams = query.order_by(Camera.display_order.asc(), Camera.id.asc()).all()
    is_viewer = current_user and current_user.role == UserRoleEnum.QUAN_SAT.value
    res_list = []
    for c in cams:
        item = build_camera_response(c)
        if is_viewer:
            item.detection_zone = None
            item.action_group_name = None
            item.action_group_front_name = None
            item.action_group_rear_name = None
        res_list.append(item)
    return res_list

@router.get("/zones")
def get_all_zones(db: Session = Depends(get_db)):
    """Lấy danh sách các Vùng (Zone) duy nhất đang có trong hệ thống"""
    zones = db.query(Camera.zone_code, Camera.zone_name).distinct().all()
    result = []
    seen = set()
    for zc, zn in zones:
        if zc and zc not in seen:
            seen.add(zc)
            result.append({
                "zone_code": zc,
                "zone_name": zn or zc
            })
    if not result:
        result = [
            {"zone_code": code, "zone_name": name}
            for code, name in DEFAULT_ZONE_LABELS.items()
            if code in ("TRUONGLAI", "KHO_BAI", "GS_PHONGTHI")
        ]
    return result

@router.get("/{camera_id}", response_model=CameraResponse)
def get_camera_by_id(camera_id: int, request: Request, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if not check_camera_access(camera_id, current_user):
        raise HTTPException(status_code=403, detail="Tài khoản của bạn không có quyền xem camera này.")

    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=404, detail="Không tìm thấy Camera.")
    return build_camera_response(cam)

@router.post("", response_model=CameraResponse, status_code=status.HTTP_201_CREATED)
def create_camera(cam_in: CameraCreate, db: Session = Depends(get_db), current_user=Depends(admin_only)):
    zone_code = (cam_in.zone_code or "TRUONGLAI").strip().upper()
    zone_name = cam_in.zone_name.strip() if (cam_in.zone_name and cam_in.zone_name.strip()) else DEFAULT_ZONE_LABELS.get(zone_code, zone_code)
    camera_function = (cam_in.camera_function or "ANPR").strip().upper()

    camera_code = cam_in.camera_code.strip() if (cam_in.camera_code and cam_in.camera_code.strip()) else None

    new_cam = Camera(
        camera_name=cam_in.camera_name.strip(),
        camera_code=camera_code,
        rtsp_url=cam_in.rtsp_url.strip(),
        target_fps=cam_in.target_fps,
        is_active=cam_in.is_active,
        is_recording=bool(cam_in.is_recording),
        display_order=cam_in.display_order if cam_in.display_order is not None else 0,
        zone_code=zone_code,
        zone_name=zone_name,
        camera_function=camera_function,
        action_group_id=cam_in.action_group_id,
        action_group_front_id=cam_in.action_group_front_id,
        action_group_rear_id=cam_in.action_group_rear_id,
        traffic_direction=cam_in.traffic_direction or "TWO_WAY",
        detection_zone=cam_in.detection_zone,
        webhook_events=cam_in.webhook_events or "CREATE,UPDATE",
        person_cooldown_seconds=max(1, int(cam_in.person_cooldown_seconds)) if cam_in.person_cooldown_seconds is not None else 15,
        person_alert_enabled=bool(cam_in.person_alert_enabled) if cam_in.person_alert_enabled is not None else True,
        person_in_direction=(cam_in.person_in_direction or "TOP_TO_BOTTOM").strip().upper(),
        person_direction_filter=(cam_in.person_direction_filter or "BOTH").strip().upper(),
        person_identify_enabled=bool(getattr(cam_in, "person_identify_enabled", False)),
    )
    if cam_in.person_event_type_ids:
        new_cam.person_event_types = _resolve_person_event_types(db, cam_in.person_event_type_ids)
    db.add(new_cam)
    db.commit()
    db.refresh(new_cam)

    assigned_et_ids = [et.id for et in (new_cam.person_event_types or [])]
    if stream_manager_ref and new_cam.is_active:
        import threading
        threading.Thread(
            target=stream_manager_ref.start_camera,
            kwargs=dict(
                camera_id=new_cam.id,
                camera_name=new_cam.camera_name,
                rtsp_url=new_cam.rtsp_url,
                target_fps=new_cam.target_fps,
                detection_zone=new_cam.detection_zone,
                camera_function=new_cam.camera_function,
                is_recording=new_cam.is_recording,
                person_in_direction=new_cam.person_in_direction,
                person_direction_filter=new_cam.person_direction_filter,
                person_cooldown_seconds=new_cam.person_cooldown_seconds,
                person_identify_enabled=bool(new_cam.person_identify_enabled),
                person_event_type_ids=assigned_et_ids,
            ),
            daemon=True
        ).start()

    return build_camera_response(new_cam)

@router.put("/{camera_id}", response_model=CameraResponse)
def update_camera(camera_id: int, cam_in: CameraUpdate, db: Session = Depends(get_db), current_user=Depends(admin_only)):
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=404, detail="Không tìm thấy Camera.")

    if cam_in.camera_name is not None:
        cam.camera_name = cam_in.camera_name.strip()
    if "camera_code" in cam_in.model_fields_set:
        cam.camera_code = cam_in.camera_code.strip() if (cam_in.camera_code and cam_in.camera_code.strip()) else None
    if cam_in.rtsp_url is not None:
        cam.rtsp_url = cam_in.rtsp_url.strip()
    if cam_in.target_fps is not None:
        cam.target_fps = cam_in.target_fps
    if cam_in.is_active is not None:
        cam.is_active = cam_in.is_active
    if cam_in.is_recording is not None:
        cam.is_recording = bool(cam_in.is_recording)
    if "display_order" in cam_in.model_fields_set:
        cam.display_order = cam_in.display_order if cam_in.display_order is not None else 0
    if cam_in.zone_code is not None:
        cam.zone_code = cam_in.zone_code.strip().upper()
        if cam_in.zone_name is None:
            cam.zone_name = DEFAULT_ZONE_LABELS.get(cam.zone_code, cam.zone_code)
    if cam_in.zone_name is not None:
        cam.zone_name = cam_in.zone_name.strip()
    if cam_in.camera_function is not None:
        cam.camera_function = cam_in.camera_function.strip().upper()
    
    # Xử lý gán / hủy gán Nhóm Hành Động an toàn
    if "action_group_id" in cam_in.model_fields_set:
        if cam_in.action_group_id and cam_in.action_group_id > 0:
            ag = db.query(ActionGroup).filter(ActionGroup.id == cam_in.action_group_id).first()
            cam.action_group_id = ag.id if ag else None
        else:
            cam.action_group_id = None

    if "action_group_front_id" in cam_in.model_fields_set:
        if cam_in.action_group_front_id and cam_in.action_group_front_id > 0:
            ag_f = db.query(ActionGroup).filter(ActionGroup.id == cam_in.action_group_front_id).first()
            cam.action_group_front_id = ag_f.id if ag_f else None
        else:
            cam.action_group_front_id = None

    if "action_group_rear_id" in cam_in.model_fields_set:
        if cam_in.action_group_rear_id and cam_in.action_group_rear_id > 0:
            ag_r = db.query(ActionGroup).filter(ActionGroup.id == cam_in.action_group_rear_id).first()
            cam.action_group_rear_id = ag_r.id if ag_r else None
        else:
            cam.action_group_rear_id = None

    if "detection_zone" in cam_in.model_fields_set:
        cam.detection_zone = cam_in.detection_zone.strip() if (cam_in.detection_zone and cam_in.detection_zone.strip()) else None
    if cam_in.traffic_direction is not None:
        cam.traffic_direction = cam_in.traffic_direction.strip().upper()
    if cam_in.webhook_events is not None:
        cam.webhook_events = cam_in.webhook_events.strip()
    if cam_in.person_cooldown_seconds is not None:
        cam.person_cooldown_seconds = max(1, int(cam_in.person_cooldown_seconds))
    if cam_in.person_alert_enabled is not None:
        cam.person_alert_enabled = bool(cam_in.person_alert_enabled)
    if cam_in.person_in_direction is not None:
        cam.person_in_direction = cam_in.person_in_direction.strip().upper()
    if cam_in.person_direction_filter is not None:
        cam.person_direction_filter = cam_in.person_direction_filter.strip().upper()
    if cam_in.person_identify_enabled is not None:
        cam.person_identify_enabled = bool(cam_in.person_identify_enabled)
    if "person_event_type_ids" in cam_in.model_fields_set:
        cam.person_event_types = _resolve_person_event_types(db, cam_in.person_event_type_ids)

    db.commit()
    db.refresh(cam)

    assigned_et_ids = [et.id for et in (cam.person_event_types or [])]
    if stream_manager_ref:
        stream_manager_ref.update_camera_runtime(
            camera_id=cam.id,
            camera_name=cam.camera_name,
            rtsp_url=cam.rtsp_url,
            target_fps=cam.target_fps,
            detection_zone=cam.detection_zone,
            camera_function=cam.camera_function,
            is_active=cam.is_active,
            is_recording=cam.is_recording,
            person_in_direction=cam.person_in_direction,
            person_direction_filter=cam.person_direction_filter,
            person_cooldown_seconds=cam.person_cooldown_seconds,
            person_identify_enabled=bool(cam.person_identify_enabled),
            person_event_type_ids=assigned_et_ids,
        )

    return build_camera_response(cam)

@router.post("/{camera_id}/toggle-recording", response_model=CameraResponse)
def toggle_camera_recording(camera_id: int, db: Session = Depends(get_db), current_user=Depends(admin_only)):
    """Bật hoặc Tắt nhanh tính năng lưu video cho 1 camera"""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=404, detail="Không tìm thấy Camera.")

    cam.is_recording = not bool(cam.is_recording)
    db.commit()
    db.refresh(cam)

    if stream_manager_ref:
        stream_manager_ref.set_camera_recording(camera_id, cam.is_recording)

    return build_camera_response(cam)

@router.delete("/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_camera(camera_id: int, db: Session = Depends(get_db), current_user=Depends(admin_only)):
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=404, detail="Không tìm thấy Camera.")

    if stream_manager_ref:
        stream_manager_ref.stop_camera(camera_id)

    db.delete(cam)
    db.commit()
    return None

@router.get("/{camera_id}/snapshot")
def get_camera_snapshot(
    camera_id: int, 
    request: Request,
    w: Optional[int] = None,
    q: Optional[int] = None,
    overlay: Optional[int] = None
):
    db = SessionLocal()
    show_overlay = True
    try:
        current_user = get_current_user_optional(request, db)
        if not check_camera_access(camera_id, current_user):
            raise HTTPException(status_code=403, detail="Tài khoản của bạn không có quyền xem hình ảnh camera này.")
        if current_user and current_user.role == UserRoleEnum.QUAN_SAT.value:
            show_overlay = False
        elif overlay is not None and overlay == 0:
            show_overlay = False
    finally:
        db.close()

    if not stream_manager_ref:
        raise HTTPException(status_code=503, detail="Stream Manager chưa sẵn sàng.")

    # Giới hạn kích thước và chất lượng an toàn
    target_w = w if (w and 120 <= w <= 1920) else None
    target_q = q if (q and 30 <= q <= 95) else 75

    jpeg_bytes = stream_manager_ref.get_camera_snapshot(camera_id, width=target_w, quality=target_q, overlay=show_overlay)
    if not jpeg_bytes:
        raise HTTPException(status_code=404, detail="Không có hình ảnh snapshot.")
    return Response(
        content=jpeg_bytes, 
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )

@router.get("/{camera_id}/stream")
def get_camera_stream(camera_id: int, request: Request, overlay: Optional[int] = None):
    db = SessionLocal()
    show_overlay = True
    try:
        current_user = get_current_user_optional(request, db)
        if not check_camera_access(camera_id, current_user):
            raise HTTPException(status_code=403, detail="Tài khoản của bạn không có quyền xem luồng camera này.")
        if current_user and current_user.role == UserRoleEnum.QUAN_SAT.value:
            show_overlay = False
        elif overlay is not None and overlay == 0:
            show_overlay = False
    finally:
        db.close()

    if not stream_manager_ref:
        raise HTTPException(status_code=503, detail="Stream Manager chưa sẵn sàng.")

    def mjpeg_generator():
        while True:
            jpeg_bytes = stream_manager_ref.get_camera_snapshot(camera_id, overlay=show_overlay)
            if jpeg_bytes:
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n\r\n' + jpeg_bytes + b'\r\n')
            time.sleep(0.08)

    return StreamingResponse(mjpeg_generator(), media_type="multipart/x-mixed-replace; boundary=frame")

@router.put("/reorder", status_code=status.HTTP_200_OK)
def reorder_cameras(
    req: CameraReorderRequest,
    db: Session = Depends(get_db),
    current_user=Depends(admin_only)
):
    """Cập nhật thứ tự hiển thị của nhiều camera cùng lúc"""
    for item in req.items:
        db.query(Camera).filter(Camera.id == item.id).update({"display_order": item.display_order})
    db.commit()
    return {"success": True, "message": "Đã cập nhật thứ tự hiển thị thành công."}

@router.post("/{camera_id}/move", status_code=status.HTTP_200_OK)
def move_camera_order(
    camera_id: int,
    direction: str,  # "up" hoặc "down"
    db: Session = Depends(get_db),
    current_user=Depends(admin_only)
):
    """Đổi nhanh thứ tự hiển thị camera lên trước (up) hoặc xuống sau (down)"""
    current_cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not current_cam:
        raise HTTPException(status_code=404, detail="Không tìm thấy Camera.")

    all_cams = db.query(Camera).order_by(Camera.display_order.asc(), Camera.id.asc()).all()
    # Chuẩn hóa lại thứ tự cách đều 10 đơn vị
    for idx, c in enumerate(all_cams):
        c.display_order = (idx + 1) * 10

    idx = all_cams.index(current_cam)
    if direction == "up" and idx > 0:
        prev_cam = all_cams[idx - 1]
        current_cam.display_order, prev_cam.display_order = prev_cam.display_order, current_cam.display_order
    elif direction == "down" and idx < len(all_cams) - 1:
        next_cam = all_cams[idx + 1]
        current_cam.display_order, next_cam.display_order = next_cam.display_order, current_cam.display_order

    db.commit()
    return {"success": True}

