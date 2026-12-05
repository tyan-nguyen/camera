import io
from typing import Optional
from datetime import datetime
import xlsxwriter
from fastapi import APIRouter, Depends, Query, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import desc

from database import get_db
from models import PersonLog, Camera, UserRoleEnum
from schemas import PaginatedPersonLogs, PersonLogResponse, BatchDeleteLogsRequest
from auth_utils import get_current_user, get_current_user_optional, require_roles
from websocket_manager import websocket_manager

router = APIRouter(prefix="/api/v1/person-logs", tags=["Person Detection History"])

manager_or_admin = require_roles([UserRoleEnum.ADMIN.value, UserRoleEnum.QUAN_LY.value])
admin_only = require_roles([UserRoleEnum.ADMIN.value])


def _parse_filter_date(d_str: Optional[str], is_end: bool = False) -> Optional[datetime]:
    if not d_str:
        return None
    clean_d = d_str.strip().replace("T", " ").rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(clean_d, fmt)
            if fmt == "%Y-%m-%d":
                if is_end:
                    return dt.replace(hour=23, minute=59, second=59, microsecond=999999)
                return dt.replace(hour=0, minute=0, second=0, microsecond=0)
            return dt
        except ValueError:
            continue
    return None


def _format_display_date(d_str: Optional[str]) -> str:
    if not d_str or not d_str.strip():
        return ""
    dt = _parse_filter_date(d_str)
    if dt:
        clean = d_str.strip()
        if len(clean) <= 10:
            return dt.strftime("%d/%m/%Y")
        return dt.strftime("%d/%m/%Y %H:%M:%S")
    return d_str.strip()


def _build_person_logs_query(
    db: Session,
    current_user,
    camera_id: Optional[str] = None,
    zone_code: Optional[str] = None,
    direction: Optional[str] = None,
    keyword: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    monitoring_event_id: Optional[int] = None,
    identity_filter: Optional[str] = None,
    known_person_id: Optional[int] = None,
    is_deleted: bool = False,
):
    query = db.query(PersonLog)

    if is_deleted:
        if not current_user or current_user.role != UserRoleEnum.ADMIN.value:
            raise HTTPException(status_code=403, detail="Chỉ Quản trị viên (Admin) mới có quyền truy cập Thùng rác.")
        query = query.filter(PersonLog.is_deleted == True)
    else:
        query = query.filter(PersonLog.is_deleted == False)

    if current_user and current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        query = query.filter(PersonLog.camera_id.in_(allowed_ids))

    if camera_id and camera_id.strip() and camera_id.strip().upper() != "ALL":
        try:
            cid = int(camera_id.strip())
            query = query.filter(PersonLog.camera_id == cid)
        except ValueError:
            pass

    if zone_code and zone_code.strip() and zone_code.strip().upper() != "ALL":
        query = query.filter(PersonLog.zone_code == zone_code.strip().upper())

    if direction and direction.strip() and direction.strip().upper() != "ALL":
        query = query.filter(PersonLog.direction == direction.strip().upper())

    if keyword and keyword.strip():
        kw = keyword.strip()
        query = query.filter(
            (PersonLog.summary.like(f"%{kw}%"))
            | (PersonLog.monitoring_event_title.like(f"%{kw}%"))
            | (PersonLog.person_name.like(f"%{kw}%"))
            | (PersonLog.person_code.like(f"%{kw}%"))
        )

    if monitoring_event_id is not None:
        query = query.filter(PersonLog.monitoring_event_id == monitoring_event_id)

    if known_person_id is not None:
        query = query.filter(PersonLog.known_person_id == known_person_id)

    if identity_filter and identity_filter.strip().upper() not in ("", "ALL"):
        idf = identity_filter.strip().upper()
        if idf == "KNOWN":
            query = query.filter(PersonLog.known_person_id.isnot(None))
        elif idf == "UNIDENTIFIED":
            query = query.filter(PersonLog.known_person_id.is_(None))
        elif idf == "UNKNOWN_FACE":
            query = query.filter(PersonLog.identify_method == "UNKNOWN_FACE")

    if start_date:
        dt_start = _parse_filter_date(start_date, is_end=False)
        if dt_start:
            query = query.filter(PersonLog.detected_at >= dt_start)

    if end_date:
        dt_end = _parse_filter_date(end_date, is_end=True)
        if dt_end:
            query = query.filter(PersonLog.detected_at <= dt_end)

    return query


@router.get("", response_model=PaginatedPersonLogs)
def search_person_logs(
    request: Request,
    camera_id: Optional[str] = Query(None, description="ID camera"),
    zone_code: Optional[str] = Query(None, description="Mã vùng (TRUONGLAI, KHO_BAI...)"),
    direction: Optional[str] = Query(None, description="Hướng di chuyển (IN, OUT, APPEAR)"),
    keyword: Optional[str] = Query(None, description="Từ khóa tìm trong ghi chú"),
    start_date: Optional[str] = Query(None, description="Thời gian bắt đầu"),
    end_date: Optional[str] = Query(None, description="Thời gian kết thúc"),
    monitoring_event_id: Optional[int] = Query(None, description="ID sự kiện giám sát"),
    identity_filter: Optional[str] = Query(None, description="ALL, KNOWN, UNIDENTIFIED, UNKNOWN_FACE"),
    known_person_id: Optional[int] = Query(None, description="ID người quen"),
    is_deleted: bool = Query(False, description="Xem bản ghi trong thùng rác nếu True"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    current_user = get_current_user_optional(request, db)
    if current_user and current_user.role == UserRoleEnum.QUAN_SAT.value:
        return PaginatedPersonLogs(total=0, page=page, page_size=page_size, items=[])

    query = _build_person_logs_query(
        db=db,
        current_user=current_user,
        camera_id=camera_id,
        zone_code=zone_code,
        direction=direction,
        keyword=keyword,
        start_date=start_date,
        end_date=end_date,
        monitoring_event_id=monitoring_event_id,
        identity_filter=identity_filter,
        known_person_id=known_person_id,
        is_deleted=is_deleted,
    )

    total = query.count()
    logs = query.order_by(desc(PersonLog.detected_at)).offset((page - 1) * page_size).limit(page_size).all()
    cam_dict = {c.id: c.camera_name for c in db.query(Camera).all()}

    items = []
    for item in logs:
        res = PersonLogResponse.model_validate(item)
        res.camera_name = cam_dict.get(item.camera_id, f"Cam #{item.camera_id}")
        res.image_full_path = f"/static/captures/{item.image_full_path}"
        res.image_crop_path = f"/static/captures/{item.image_crop_path}"
        res.video_path = f"/static/captures/{item.video_path}" if item.video_path else None
        if item.image_face_path:
            res.image_face_path = (
                item.image_face_path
                if str(item.image_face_path).startswith("/static/")
                else f"/static/captures/{item.image_face_path}"
            )
        items.append(res)

    return PaginatedPersonLogs(total=total, page=page, page_size=page_size, items=items)


@router.get("/export-excel")
def export_person_logs_excel(
    camera_id: Optional[str] = Query(None),
    zone_code: Optional[str] = Query(None),
    direction: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    monitoring_event_id: Optional[int] = Query(None),
    identity_filter: Optional[str] = Query(None),
    known_person_id: Optional[int] = Query(None),
    is_deleted: bool = Query(False),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Xuất danh sách lịch sử phát hiện người theo bộ lọc hiện tại ra file Excel (.xlsx)."""
    if current_user.role == UserRoleEnum.QUAN_SAT.value:
        raise HTTPException(status_code=403, detail="Tài khoản Quan sát viên không có quyền xuất dữ liệu sự kiện.")

    query = _build_person_logs_query(
        db=db,
        current_user=current_user,
        camera_id=camera_id,
        zone_code=zone_code,
        direction=direction,
        keyword=keyword,
        start_date=start_date,
        end_date=end_date,
        monitoring_event_id=monitoring_event_id,
        identity_filter=identity_filter,
        known_person_id=known_person_id,
        is_deleted=is_deleted,
    )

    max_export_rows = 10000
    total = query.count()
    logs = query.order_by(desc(PersonLog.detected_at)).limit(max_export_rows).all()

    cameras = db.query(Camera).all()
    cam_dict = {c.id: c.camera_name for c in cameras}
    zone_labels = {"TRUONGLAI": "Trường Lái", "KHO_BAI": "Kho Bãi", "TRU_SO": "Trụ Sở", "KHO_XE": "Bãi Xe"}
    for c in cameras:
        if c.zone_code and c.zone_name and c.zone_code not in zone_labels:
            zone_labels[c.zone_code] = c.zone_name

    dir_labels = {
        "IN": "Đi vào cửa (IN)",
        "OUT": "Đi ra cửa (OUT)",
        "APPEAR": "Xuất hiện trong vùng (APPEAR)",
    }

    now = datetime.now()
    exporter_name = (getattr(current_user, "full_name", None) or "").strip() or current_user.username

    s_disp = _format_display_date(start_date)
    e_disp = _format_display_date(end_date)
    if s_disp and e_disp:
        time_filter_text = f"Từ {s_disp} đến {e_disp}"
    elif s_disp:
        time_filter_text = f"Từ ngày {s_disp}"
    elif e_disp:
        time_filter_text = f"Đến ngày {e_disp}"
    else:
        time_filter_text = "Tất cả thời gian"

    cam_filter_text = "Tất cả"
    if camera_id and camera_id.strip() and camera_id.strip().upper() != "ALL":
        try:
            cid = int(camera_id.strip())
            cam_filter_text = cam_dict.get(cid, f"Camera #{cid}")
        except ValueError:
            cam_filter_text = camera_id.strip()

    zone_filter_text = (
        zone_labels.get(zone_code.strip().upper(), zone_code.strip().upper())
        if (zone_code and zone_code.strip() and zone_code.strip().upper() != "ALL")
        else "Tất cả"
    )
    dir_filter_text = (
        dir_labels.get(direction.strip().upper(), direction.strip().upper())
        if (direction and direction.strip() and direction.strip().upper() != "ALL")
        else "Tất cả hướng"
    )
    kw_filter_text = keyword.strip() if (keyword and keyword.strip()) else "Tất cả"

    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {"in_memory": True})
    ws = workbook.add_worksheet("Lich su phat hien nguoi")
    ws.set_landscape()
    ws.set_paper(9)
    ws.fit_to_pages(1, 0)
    ws.set_margins(left=0.4, right=0.4, top=0.5, bottom=0.5)

    base_font = "Arial"
    fmt_title = workbook.add_format({
        "font_name": base_font, "font_size": 15, "bold": True,
        "font_color": "#0F172A", "align": "center", "valign": "vcenter",
    })
    fmt_subtitle = workbook.add_format({
        "font_name": base_font, "font_size": 10, "italic": True,
        "font_color": "#334155", "align": "center", "valign": "vcenter",
    })
    fmt_filter_section = workbook.add_format({
        "font_name": base_font, "font_size": 10, "bold": True,
        "font_color": "#9A3412", "bg_color": "#FFEDD5",
        "border": 1, "border_color": "#FDBA74",
        "align": "left", "valign": "vcenter", "indent": 1,
    })
    fmt_filter_label = workbook.add_format({
        "font_name": base_font, "font_size": 9.5, "bold": True,
        "font_color": "#1E293B", "bg_color": "#F1F5F9",
        "border": 1, "border_color": "#CBD5E1",
        "align": "left", "valign": "vcenter", "indent": 1,
    })
    fmt_filter_value = workbook.add_format({
        "font_name": base_font, "font_size": 9.5,
        "font_color": "#0F172A", "bg_color": "#FFFFFF",
        "border": 1, "border_color": "#CBD5E1",
        "align": "left", "valign": "vcenter", "indent": 1, "text_wrap": True,
    })
    fmt_th = workbook.add_format({
        "font_name": base_font, "font_size": 10, "bold": True,
        "font_color": "#FFFFFF", "bg_color": "#1E3A8A",
        "border": 1, "border_color": "#1E40AF",
        "align": "center", "valign": "vcenter", "text_wrap": True,
    })

    def _cell_fmt(bg="#FFFFFF", align="left", bold=False, color="#0F172A"):
        return workbook.add_format({
            "font_name": base_font, "font_size": 9.5, "bold": bold,
            "font_color": color, "bg_color": bg,
            "border": 1, "border_color": "#CBD5E1",
            "align": align, "valign": "vcenter", "text_wrap": True,
        })

    row_styles = {
        bg: {
            "center": _cell_fmt(bg=bg, align="center"),
            "dir_in": _cell_fmt(bg=bg, align="center", bold=True, color="#0D9488"),
            "dir_out": _cell_fmt(bg=bg, align="center", bold=True, color="#D97706"),
            "dir_appear": _cell_fmt(bg=bg, align="center", bold=True, color="#475569"),
            "left": _cell_fmt(bg=bg, align="left"),
        }
        for bg in ("#FFFFFF", "#F8FAFC")
    }

    fmt_empty = workbook.add_format({
        "font_name": base_font, "font_size": 10, "italic": True,
        "font_color": "#64748B", "border": 1, "border_color": "#CBD5E1",
        "align": "center", "valign": "vcenter",
    })
    fmt_sig_date = workbook.add_format({
        "font_name": base_font, "font_size": 10, "italic": True,
        "font_color": "#1E293B", "align": "center", "valign": "vcenter",
    })
    fmt_sig_title = workbook.add_format({
        "font_name": base_font, "font_size": 10.5, "bold": True,
        "font_color": "#0F172A", "align": "center", "valign": "vcenter",
    })
    fmt_sig_note = workbook.add_format({
        "font_name": base_font, "font_size": 9, "italic": True,
        "font_color": "#475569", "align": "center", "valign": "vcenter",
    })
    fmt_sig_name = workbook.add_format({
        "font_name": base_font, "font_size": 11, "bold": True,
        "font_color": "#0F172A", "align": "center", "valign": "vcenter",
    })

    headers = [
        "STT", "Mã SK", "Thời gian ghi nhận", "Camera", "Khu vực / Vùng",
        "Hướng di chuyển", "Số người", "Danh tính", "Độ tin cậy AI", "Lịch sự kiện", "Ghi chú / Mô tả",
    ]
    if is_deleted:
        headers.append("Thông tin xóa")

    col_widths = [6, 10, 20, 24, 16, 22, 11, 24, 14, 24, 38] + ([26] if is_deleted else [])
    for col_idx, width in enumerate(col_widths):
        ws.set_column(col_idx, col_idx, width)

    last_col = len(col_widths) - 1
    cur_row = 0

    report_title = (
        "BÁO CÁO LỊCH SỬ SỰ KIỆN PHÁT HIỆN NGƯỜI (THÙNG RÁC)"
        if is_deleted
        else "BÁO CÁO LỊCH SỬ SỰ KIỆN PHÁT HIỆN NGƯỜI"
    )
    ws.set_row(cur_row, 28)
    ws.merge_range(cur_row, 0, cur_row, last_col, report_title, fmt_title)
    cur_row += 1

    count_note = f"Tổng số: {total} sự kiện"
    if total > len(logs):
        count_note += f" (Xuất {len(logs)} bản ghi mới nhất)"
    ws.set_row(cur_row, 20)
    ws.merge_range(
        cur_row, 0, cur_row, last_col,
        f"Ngày xuất: {now.strftime('%d/%m/%Y %H:%M:%S')}   |   {count_note}",
        fmt_subtitle,
    )
    cur_row += 1

    ws.set_row(cur_row, 8)
    cur_row += 1

    ws.set_row(cur_row, 22)
    ws.merge_range(cur_row, 0, cur_row, last_col, "THÔNG TIN BỘ LỌC ÁP DỤNG", fmt_filter_section)
    cur_row += 1

    filter_pairs = [
        ("Thời gian:", time_filter_text, "Khu vực / Vùng:", zone_filter_text),
        ("Camera:", cam_filter_text, "Hướng di chuyển:", dir_filter_text),
        ("Từ khóa ghi chú:", kw_filter_text, "Nguồn dữ liệu:", "Thùng rác" if is_deleted else "Danh sách sự kiện chính"),
    ]
    mid_col = 4
    for lbl1, val1, lbl2, val2 in filter_pairs:
        ws.set_row(cur_row, 20)
        ws.merge_range(cur_row, 0, cur_row, 1, lbl1, fmt_filter_label)
        ws.merge_range(cur_row, 2, cur_row, mid_col, val1, fmt_filter_value)
        ws.merge_range(cur_row, mid_col + 1, cur_row, mid_col + 2, lbl2, fmt_filter_label)
        ws.merge_range(cur_row, mid_col + 3, cur_row, last_col, val2, fmt_filter_value)
        cur_row += 1

    ws.set_row(cur_row, 10)
    cur_row += 1

    ws.set_row(cur_row, 26)
    for col_idx, h_text in enumerate(headers):
        ws.write(cur_row, col_idx, h_text, fmt_th)
    cur_row += 1

    if not logs:
        ws.set_row(cur_row, 24)
        ws.merge_range(cur_row, 0, cur_row, last_col, "Không có sự kiện phát hiện người phù hợp với bộ lọc.", fmt_empty)
        cur_row += 1
    else:
        for idx, item in enumerate(logs, start=1):
            bg = "#FFFFFF" if idx % 2 == 1 else "#F8FAFC"
            st = row_styles[bg]

            cam_name = cam_dict.get(item.camera_id, f"Cam #{item.camera_id}")
            zone_name = zone_labels.get((item.zone_code or "").upper(), item.zone_code or "-")
            detected_str = item.detected_at.strftime("%d/%m/%Y %H:%M:%S") if item.detected_at else ""
            raw_dir = (item.direction or "APPEAR").upper()
            dir_str = dir_labels.get(raw_dir, raw_dir)
            dir_style = "dir_in" if raw_dir == "IN" else ("dir_out" if raw_dir == "OUT" else "dir_appear")
            conf_str = f"{(item.confidence_score or 0.0) * 100:.1f}%"
            person_name_str = (getattr(item, "person_name", None) or "").strip() or "-"
            if getattr(item, "person_code", None):
                person_name_str = f"{person_name_str} ({item.person_code})"
            event_title_str = (getattr(item, "monitoring_event_title", None) or "").strip() or "Toàn thời gian (24/7)"
            summary_str = (item.summary or "").strip()

            row_vals = [
                (idx, "center"),
                (f"#{item.id}", "center"),
                (detected_str, "center"),
                (cam_name, "left"),
                (zone_name, "center"),
                (dir_str, dir_style),
                (item.person_count or 1, "center"),
                (person_name_str, "left"),
                (conf_str, "center"),
                (event_title_str, "left"),
                (summary_str, "left"),
            ]
            if is_deleted:
                del_at = item.deleted_at.strftime("%d/%m/%Y %H:%M:%S") if item.deleted_at else "N/A"
                row_vals.append((f"Xóa lúc {del_at} bởi {item.deleted_by or 'admin'}", "left"))

            ws.set_row(cur_row, 24 if len(summary_str) > 40 else 20)
            for col_idx, (val, style_key) in enumerate(row_vals):
                ws.write(cur_row, col_idx, val, st[style_key])
            cur_row += 1

    cur_row += 2
    sig_start_col = max(5, last_col - 2)
    ws.set_row(cur_row, 18)
    ws.merge_range(
        cur_row, sig_start_col, cur_row, last_col,
        f"Ngày {now.day:02d} tháng {now.month:02d} năm {now.year}",
        fmt_sig_date,
    )
    cur_row += 1
    ws.set_row(cur_row, 20)
    ws.merge_range(cur_row, sig_start_col, cur_row, last_col, "NGƯỜI XUẤT BÁO CÁO", fmt_sig_title)
    cur_row += 1
    ws.set_row(cur_row, 16)
    ws.merge_range(cur_row, sig_start_col, cur_row, last_col, "(Ký, ghi rõ họ tên)", fmt_sig_note)
    cur_row += 1
    for _ in range(4):
        ws.set_row(cur_row, 18)
        cur_row += 1
    ws.set_row(cur_row, 22)
    ws.merge_range(cur_row, sig_start_col, cur_row, last_col, exporter_name, fmt_sig_name)

    workbook.close()
    output.seek(0)

    filename = f"Lich_su_phat_hien_nguoi_{now.strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/trash/count")
def get_person_trash_count(db: Session = Depends(get_db), current_user=Depends(admin_only)):
    count = db.query(PersonLog).filter(PersonLog.is_deleted == True).count()
    return {"count": count}


@router.delete("/trash/empty")
def empty_person_trash_bin(db: Session = Depends(get_db), current_user=Depends(admin_only)):
    deleted_count = db.query(PersonLog).filter(PersonLog.is_deleted == True).delete()
    db.commit()
    return {"success": True, "deleted_count": deleted_count}


@router.post("/batch-delete")
def batch_delete_person_logs(
    payload: BatchDeleteLogsRequest,
    db: Session = Depends(get_db),
    current_user=Depends(manager_or_admin),
):
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Danh sách ID sự kiện không được để trống.")
    query = db.query(PersonLog).filter(PersonLog.id.in_(payload.log_ids), PersonLog.is_deleted == False)
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        query = query.filter(PersonLog.camera_id.in_(allowed_ids))

    logs = query.all()
    now = datetime.now()
    uname = current_user.username if current_user else "admin"
    for item in logs:
        item.is_deleted = True
        item.deleted_at = now
        item.deleted_by = uname
    db.commit()
    return {"success": True, "deleted_count": len(logs)}


@router.post("/trash/batch-restore")
def batch_restore_person_logs(
    payload: BatchDeleteLogsRequest,
    db: Session = Depends(get_db),
    current_user=Depends(admin_only),
):
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Danh sách ID sự kiện không được để trống.")
    logs = db.query(PersonLog).filter(PersonLog.id.in_(payload.log_ids), PersonLog.is_deleted == True).all()
    for item in logs:
        item.is_deleted = False
        item.deleted_at = None
        item.deleted_by = None
    db.commit()
    return {"success": True, "restored_count": len(logs)}


@router.post("/trash/batch-permanent-delete")
def batch_permanent_delete_person_logs(
    payload: BatchDeleteLogsRequest,
    db: Session = Depends(get_db),
    current_user=Depends(admin_only),
):
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Danh sách ID sự kiện không được để trống.")
    logs = db.query(PersonLog).filter(PersonLog.id.in_(payload.log_ids), PersonLog.is_deleted == True).all()
    for item in logs:
        db.delete(item)
    db.commit()
    return {"success": True, "deleted_count": len(logs)}


@router.delete("/{log_id}")
def delete_person_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(manager_or_admin),
):
    log_item = db.query(PersonLog).filter(PersonLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện phát hiện người.")
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        if log_item.camera_id not in allowed_ids:
            raise HTTPException(status_code=403, detail="Bạn không có quyền xóa sự kiện của camera này.")

    log_item.is_deleted = True
    log_item.deleted_at = datetime.now()
    log_item.deleted_by = current_user.username if current_user else "admin"
    db.commit()
    try:
        websocket_manager.broadcast_sync({"event": "person_deleted", "data": {"id": log_id}})
    except Exception:
        pass
    return {"success": True, "message": f"Đã chuyển sự kiện #{log_id} vào thùng rác."}


@router.post("/{log_id}/restore", response_model=PersonLogResponse)
def restore_person_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(admin_only),
):
    log_item = db.query(PersonLog).filter(PersonLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện trong thùng rác.")
    log_item.is_deleted = False
    log_item.deleted_at = None
    log_item.deleted_by = None
    db.commit()
    db.refresh(log_item)

    cam = db.query(Camera).filter(Camera.id == log_item.camera_id).first()
    res = PersonLogResponse.model_validate(log_item)
    res.camera_name = cam.camera_name if cam else f"Cam #{log_item.camera_id}"
    res.image_full_path = f"/static/captures/{log_item.image_full_path}"
    res.image_crop_path = f"/static/captures/{log_item.image_crop_path}"
    res.video_path = f"/static/captures/{log_item.video_path}" if log_item.video_path else None
    return res


@router.delete("/{log_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
def permanent_delete_person_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(admin_only),
):
    log_item = db.query(PersonLog).filter(PersonLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện phát hiện người.")
    db.delete(log_item)
    db.commit()
    return None
