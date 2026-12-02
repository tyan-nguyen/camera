import os
import io
import json
import base64
import urllib.request
import urllib.parse
from typing import Optional
from datetime import datetime
import cv2
import numpy as np
import xlsxwriter
from fastapi import APIRouter, Depends, Query, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import desc

from config import settings
from database import get_db
from models import VehicleLog, Camera, ActionGroup, UserRoleEnum
from schemas import (
    PaginatedVehicleLogs,
    VehicleLogResponse,
    VehicleLogUpdate,
    BatchDeleteLogsRequest,
    RecaptureImageRequest,
)
from auth_utils import get_current_user, get_current_user_optional, require_roles
from settings_manager import settings_manager

router = APIRouter(prefix="/api/v1/vehicle-logs", tags=["Vehicle Logs History"])

manager_or_admin = require_roles([UserRoleEnum.ADMIN.value, UserRoleEnum.QUAN_LY.value])
admin_only = require_roles([UserRoleEnum.ADMIN.value])

def _parse_filter_date(d_str: Optional[str], is_end: bool = False) -> Optional[datetime]:
    """Chuẩn hóa chuỗi ngày lọc từ client (YYYY-MM-DD, YYYY-MM-DD HH:MM:SS, ISO)."""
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


def _build_vehicle_logs_query(
    db: Session,
    current_user,
    plate_number: Optional[str] = None,
    camera_id: Optional[str] = None,
    zone_code: Optional[str] = None,
    action_group_id: Optional[int] = None,
    action_status: Optional[str] = None,
    vehicle_classification: Optional[str] = None,
    vehicle_view: Optional[str] = None,
    vehicle_type: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    is_deleted: bool = False,
):
    """Xây dựng truy vấn lọc danh sách sự kiện dùng chung cho tìm kiếm phân trang và xuất Excel."""
    query = db.query(VehicleLog)

    if is_deleted:
        if not current_user or current_user.role != UserRoleEnum.ADMIN.value:
            raise HTTPException(status_code=403, detail="Chỉ Quản trị viên (Admin) mới có quyền truy cập Thùng rác.")
        query = query.filter(VehicleLog.is_deleted == True)
    else:
        query = query.filter(VehicleLog.is_deleted == False)

    if current_user and current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        query = query.filter(VehicleLog.camera_id.in_(allowed_ids))

    if plate_number and plate_number.strip():
        clean_plate = plate_number.strip().upper()
        query = query.filter(VehicleLog.plate_number.like(f"%{clean_plate}%"))

    if camera_id and camera_id.strip() and camera_id.strip().upper() != "ALL":
        try:
            cid = int(camera_id.strip())
            query = query.filter(VehicleLog.camera_id == cid)
        except ValueError:
            pass

    if zone_code and zone_code.strip() and zone_code.strip().upper() != "ALL":
        query = query.filter(VehicleLog.zone_code == zone_code.strip().upper())

    if action_group_id and action_group_id > 0:
        query = query.filter(VehicleLog.action_group_id == action_group_id)

    if action_status and action_status.strip() and action_status.strip().upper() != "ALL":
        query = query.filter(VehicleLog.action_status == action_status.strip().upper())

    if vehicle_classification and vehicle_classification.strip() and vehicle_classification.strip().upper() != "ALL":
        query = query.filter(VehicleLog.vehicle_classification == vehicle_classification.strip().upper())

    if vehicle_view and vehicle_view.strip() and vehicle_view.strip().lower() != "all":
        query = query.filter(VehicleLog.vehicle_view == vehicle_view.strip().lower())

    if vehicle_type and vehicle_type.strip() and vehicle_type.strip().lower() != "all":
        query = query.filter(VehicleLog.vehicle_type == vehicle_type.strip().lower())

    if start_date:
        dt_start = _parse_filter_date(start_date, is_end=False)
        if dt_start:
            query = query.filter(VehicleLog.detected_at >= dt_start)

    if end_date:
        dt_end = _parse_filter_date(end_date, is_end=True)
        if dt_end:
            query = query.filter(VehicleLog.detected_at <= dt_end)

    return query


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


@router.get("", response_model=PaginatedVehicleLogs)
def search_vehicle_logs(
    request: Request,
    plate_number: Optional[str] = Query(None, description="Biển số cần tìm kiếm"),
    camera_id: Optional[str] = Query(None, description="ID camera"),
    zone_code: Optional[str] = Query(None, description="Mã vùng (TRUONGLAI, KHO_BAI...)"),
    action_group_id: Optional[int] = Query(None, description="ID nhóm hành động"),
    action_status: Optional[str] = Query(None, description="Trạng thái hành động (APPROVED, UNPLANNED, REJECTED, WARNING...)"),
    vehicle_classification: Optional[str] = Query(None, description="Phân loại đối tượng xe (INTERNAL_VALID, INTERNAL_UNPLANNED, EXTERNAL_UNKNOWN...)"),
    vehicle_view: Optional[str] = Query(None, description="Góc nhìn phương tiện (front, rear, unknown)"),
    vehicle_type: Optional[str] = Query(None, description="Loại phương tiện (car, motorcycle)"),
    start_date: Optional[str] = Query(None, description="Thời gian bắt đầu (YYYY-MM-DD HH:MM:SS)"),
    end_date: Optional[str] = Query(None, description="Thời gian kết thúc (YYYY-MM-DD HH:MM:SS)"),
    is_deleted: bool = Query(False, description="Xem bản ghi trong thùng rác nếu True"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    current_user = get_current_user_optional(request, db)
    # 0. Quyền quan sát: Chặn hoàn toàn không được xem dữ liệu sự kiện / đếm xe
    if current_user and current_user.role == UserRoleEnum.QUAN_SAT.value:
        return PaginatedVehicleLogs(total=0, page=page, page_size=page_size, items=[])

    query = _build_vehicle_logs_query(
        db=db,
        current_user=current_user,
        plate_number=plate_number,
        camera_id=camera_id,
        zone_code=zone_code,
        action_group_id=action_group_id,
        action_status=action_status,
        vehicle_classification=vehicle_classification,
        vehicle_view=vehicle_view,
        vehicle_type=vehicle_type,
        start_date=start_date,
        end_date=end_date,
        is_deleted=is_deleted,
    )

    total = query.count()
    logs = query.order_by(desc(VehicleLog.detected_at)).offset((page - 1) * page_size).limit(page_size).all()

    # Dynamic camera name mapping
    cam_dict = {c.id: c.camera_name for c in db.query(Camera).all()}

    response_items = []
    for item in logs:
        res = VehicleLogResponse.model_validate(item)
        res.camera_name = cam_dict.get(item.camera_id, f"Cam #{item.camera_id}")
        res.image_full_path = f"/static/captures/{item.image_full_path}"
        res.image_plate_path = f"/static/captures/{item.image_plate_path}"
        res.original_image_full_path = f"/static/captures/{item.original_image_full_path}" if item.original_image_full_path else None
        res.original_image_plate_path = f"/static/captures/{item.original_image_plate_path}" if item.original_image_plate_path else None
        res.video_path = f"/static/captures/{item.video_path}" if item.video_path else None
        response_items.append(res)

    return PaginatedVehicleLogs(
        total=total,
        page=page,
        page_size=page_size,
        items=response_items
    )


@router.get("/export-excel")
def export_vehicle_logs_excel(
    plate_number: Optional[str] = Query(None, description="Biển số cần tìm kiếm"),
    camera_id: Optional[str] = Query(None, description="ID camera"),
    zone_code: Optional[str] = Query(None, description="Mã vùng (TRUONGLAI, KHO_BAI...)"),
    action_group_id: Optional[int] = Query(None, description="ID nhóm hành động"),
    action_status: Optional[str] = Query(None, description="Trạng thái hành động"),
    vehicle_classification: Optional[str] = Query(None, description="Phân loại đối tượng xe"),
    vehicle_view: Optional[str] = Query(None, description="Góc nhìn phương tiện"),
    vehicle_type: Optional[str] = Query(None, description="Loại phương tiện"),
    start_date: Optional[str] = Query(None, description="Thời gian bắt đầu"),
    end_date: Optional[str] = Query(None, description="Thời gian kết thúc"),
    is_deleted: bool = Query(False, description="Xuất bản ghi trong thùng rác nếu True"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Xuất danh sách sự kiện theo bộ lọc hiện tại ra file Excel (.xlsx)."""
    if current_user.role == UserRoleEnum.QUAN_SAT.value:
        raise HTTPException(status_code=403, detail="Tài khoản Quan sát viên không có quyền xuất dữ liệu sự kiện.")

    query = _build_vehicle_logs_query(
        db=db,
        current_user=current_user,
        plate_number=plate_number,
        camera_id=camera_id,
        zone_code=zone_code,
        action_group_id=action_group_id,
        action_status=action_status,
        vehicle_classification=vehicle_classification,
        vehicle_view=vehicle_view,
        vehicle_type=vehicle_type,
        start_date=start_date,
        end_date=end_date,
        is_deleted=is_deleted,
    )

    max_export_rows = 10000
    total = query.count()
    logs = query.order_by(desc(VehicleLog.detected_at)).limit(max_export_rows).all()

    cameras = db.query(Camera).all()
    cam_dict = {c.id: c.camera_name for c in cameras}

    zone_labels = {
        "TRUONGLAI": "Trường Lái",
        "KHO_BAI": "Kho Bãi",
    }
    for c in cameras:
        if c.zone_code and c.zone_name and c.zone_code not in zone_labels:
            zone_labels[c.zone_code] = c.zone_name

    vtype_labels = {
        "car": "Ô tô",
        "motorcycle": "Xe máy",
        "unknown": "Không rõ",
    }
    vview_labels = {
        "front": "Mặt trước",
        "rear": "Mặt sau",
        "unknown": "Không rõ",
    }
    classification_labels = {
        "INTERNAL_VALID": "Xe nội bộ (Có kế hoạch)",
        "INTERNAL_UNPLANNED": "Xe nội bộ (Không kế hoạch)",
        "EXTERNAL_UNKNOWN": "Xe lạ / Ngoài danh sách",
    }
    status_labels = {
        "APPROVED": "Hợp lệ (Approved)",
        "UNPLANNED": "Không kế hoạch (Unplanned)",
        "REJECTED": "Từ chối (Rejected)",
        "WARNING": "Cảnh báo (Warning)",
        "INFO": "Thông tin (Info)",
    }

    now = datetime.now()
    exporter_name = (getattr(current_user, "full_name", None) or "").strip() or current_user.username

    # Chuẩn bị nhãn hiển thị các giá trị bộ lọc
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

    plate_filter_text = plate_number.strip().upper() if (plate_number and plate_number.strip()) else "Tất cả"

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
    vtype_filter_text = (
        vtype_labels.get(vehicle_type.strip().lower(), vehicle_type.strip())
        if (vehicle_type and vehicle_type.strip() and vehicle_type.strip().lower() != "all")
        else "Tất cả"
    )
    vview_filter_text = (
        vview_labels.get(vehicle_view.strip().lower(), vehicle_view.strip())
        if (vehicle_view and vehicle_view.strip() and vehicle_view.strip().lower() != "all")
        else "Tất cả"
    )
    class_filter_text = (
        classification_labels.get(vehicle_classification.strip().upper(), vehicle_classification.strip().upper())
        if (vehicle_classification and vehicle_classification.strip() and vehicle_classification.strip().upper() != "ALL")
        else "Tất cả"
    )
    status_filter_text = (
        status_labels.get(action_status.strip().upper(), action_status.strip().upper())
        if (action_status and action_status.strip() and action_status.strip().upper() != "ALL")
        else "Tất cả"
    )

    ag_filter_text = None
    if action_group_id and action_group_id > 0:
        ag_obj = db.query(ActionGroup).filter(ActionGroup.id == action_group_id).first()
        ag_filter_text = ag_obj.name if ag_obj else f"Nhóm #{action_group_id}"

    # Tạo file Excel trong RAM bằng XlsxWriter
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {"in_memory": True})
    ws = workbook.add_worksheet("Lich su su kien")
    ws.set_landscape()
    ws.set_paper(9)  # A4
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
        "font_color": "#1E3A8A", "bg_color": "#DBEAFE",
        "border": 1, "border_color": "#93C5FD",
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
            "plate": _cell_fmt(bg=bg, align="center", bold=True, color="#B45309"),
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

    # Độ rộng 12 cột (A -> L)
    col_widths = [6, 10, 20, 22, 15, 15, 11, 12, 24, 22, 32, 24]
    for col_idx, width in enumerate(col_widths):
        ws.set_column(col_idx, col_idx, width)

    last_col = len(col_widths) - 1  # 11 (L)
    cur_row = 0

    # 1. Tiêu đề & Ngày xuất
    report_title = (
        "BÁO CÁO LỊCH SỬ SỰ KIỆN NHẬN DẠNG PHƯƠNG TIỆN (THÙNG RÁC)"
        if is_deleted
        else "BÁO CÁO LỊCH SỬ SỰ KIỆN NHẬN DẠNG PHƯƠNG TIỆN"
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

    # 2. Khối thông tin Bộ lọc đang áp dụng
    ws.set_row(cur_row, 22)
    ws.merge_range(cur_row, 0, cur_row, last_col, "THÔNG TIN BỘ LỌC ÁP DỤNG", fmt_filter_section)
    cur_row += 1

    filter_pairs = [
        ("Thời gian:", time_filter_text, "Khu vực / Vùng:", zone_filter_text),
        ("Biển số xe:", plate_filter_text, "Camera:", cam_filter_text),
        ("Loại xe:", vtype_filter_text, "Mặt xe:", vview_filter_text),
        ("Đối tượng xe:", class_filter_text, "Trạng thái:", status_filter_text),
    ]
    if is_deleted or ag_filter_text:
        filter_pairs.append((
            "Nguồn dữ liệu:", "Thùng rác (Đã xóa mềm)" if is_deleted else "Danh sách sự kiện chính",
            "Nhóm hành động:", ag_filter_text or "Tất cả",
        ))

    for lbl1, val1, lbl2, val2 in filter_pairs:
        ws.set_row(cur_row, 20)
        ws.merge_range(cur_row, 0, cur_row, 1, lbl1, fmt_filter_label)
        ws.merge_range(cur_row, 2, cur_row, 5, val1, fmt_filter_value)
        ws.merge_range(cur_row, 6, cur_row, 7, lbl2, fmt_filter_label)
        ws.merge_range(cur_row, 8, cur_row, last_col, val2, fmt_filter_value)
        cur_row += 1

    ws.set_row(cur_row, 10)
    cur_row += 1

    # 3. Bảng danh sách sự kiện
    headers = [
        "STT", "Mã SK", "Thời gian ghi nhận", "Camera", "Khu vực / Vùng",
        "Biển số xe", "Loại xe", "Mặt xe", "Đối tượng xe", "Trạng thái",
        "Ghi chú / Kết quả", "Thông tin xóa" if is_deleted else "Chỉnh sửa thủ công",
    ]
    ws.set_row(cur_row, 26)
    for col_idx, h_text in enumerate(headers):
        ws.write(cur_row, col_idx, h_text, fmt_th)
    cur_row += 1

    if not logs:
        ws.set_row(cur_row, 24)
        ws.merge_range(cur_row, 0, cur_row, last_col, "Không có sự kiện nào phù hợp với bộ lọc hiện tại.", fmt_empty)
        cur_row += 1
    else:
        for idx, item in enumerate(logs, start=1):
            bg = "#FFFFFF" if idx % 2 == 1 else "#F8FAFC"
            st = row_styles[bg]

            cam_name = cam_dict.get(item.camera_id, f"Cam #{item.camera_id}")
            zone_name = zone_labels.get((item.zone_code or "").upper(), item.zone_code or "-")
            detected_str = item.detected_at.strftime("%d/%m/%Y %H:%M:%S") if item.detected_at else ""
            vtype_str = vtype_labels.get((item.vehicle_type or "car").lower(), item.vehicle_type or "Ô tô")
            vview_str = vview_labels.get((item.vehicle_view or "unknown").lower(), item.vehicle_view or "Không rõ")
            class_str = classification_labels.get((item.vehicle_classification or "").upper(), item.vehicle_classification or "-")
            status_str = status_labels.get((item.action_status or "").upper(), item.action_status or "-")
            summary_str = (item.summary or "").strip()

            if is_deleted:
                del_at = item.deleted_at.strftime("%d/%m/%Y %H:%M:%S") if item.deleted_at else "N/A"
                extra_str = f"Xóa lúc {del_at} bởi {item.deleted_by or 'admin'}"
            elif getattr(item, "is_edited", False):
                orig_p = item.original_plate_number or "N/A"
                extra_str = f"Đã sửa (Gốc: {orig_p}) bởi {item.updated_by or 'admin'}"
            else:
                extra_str = ""

            row_vals = [
                (idx, "center"),
                (f"#{item.id}", "center"),
                (detected_str, "center"),
                (cam_name, "left"),
                (zone_name, "center"),
                (item.plate_number or "", "plate"),
                (vtype_str, "center"),
                (vview_str, "center"),
                (class_str, "left"),
                (status_str, "left"),
                (summary_str, "left"),
                (extra_str, "left"),
            ]
            # Ước lượng chiều cao dòng theo độ dài ghi chú
            max_len = max(len(summary_str), len(extra_str), len(cam_name))
            ws.set_row(cur_row, 28 if max_len > 38 else 20)
            for col_idx, (val, style_key) in enumerate(row_vals):
                ws.write(cur_row, col_idx, val, st[style_key])
            cur_row += 1

    # 4. Cuối danh sách: Ngày xuất, Tên người xuất và Chữ ký
    cur_row += 2
    sig_start_col = 8
    sig_end_col = last_col  # cột I -> L

    ws.set_row(cur_row, 18)
    ws.merge_range(
        cur_row, sig_start_col, cur_row, sig_end_col,
        f"Ngày {now.day:02d} tháng {now.month:02d} năm {now.year}",
        fmt_sig_date,
    )
    cur_row += 1

    ws.set_row(cur_row, 20)
    ws.merge_range(cur_row, sig_start_col, cur_row, sig_end_col, "NGƯỜI XUẤT BÁO CÁO", fmt_sig_title)
    cur_row += 1

    ws.set_row(cur_row, 16)
    ws.merge_range(cur_row, sig_start_col, cur_row, sig_end_col, "(Ký, ghi rõ họ tên)", fmt_sig_note)
    cur_row += 1

    for _ in range(4):
        ws.set_row(cur_row, 18)
        cur_row += 1

    ws.set_row(cur_row, 22)
    ws.merge_range(cur_row, sig_start_col, cur_row, sig_end_col, exporter_name, fmt_sig_name)

    workbook.close()
    output.seek(0)

    filename = f"Lich_su_nhan_dang_xe_{now.strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@router.get("/lookup-plate-by-number")
def lookup_plate_by_number(
    number: str = Query(..., description="Mã số xe sát hạch (VD: 01, 05, 12...)"),
    current_user=Depends(manager_or_admin)
):
    """
    Tra cứu biển số xe từ mã số xe sát hạch / đào tạo qua API đối tác.
    Được cấu hình động trong System Settings (vehicle_lookup_api_url, vehicle_lookup_api_token).
    """
    clean_number = number.strip()
    if not clean_number:
        return {"success": False, "plate_number": None, "message": "Vui lòng cung cấp mã số xe."}

    current_settings = settings_manager.get_settings()
    api_url = (current_settings.get("vehicle_lookup_api_url") or "http://localhost:9999/api2/take-plate-by-number").strip()
    api_token = (current_settings.get("vehicle_lookup_api_token") or "truonglai_camera_secure_token_2026").strip()

    if not api_url:
        return {"success": False, "plate_number": None, "message": "Hệ thống chưa được cấu hình URL API tra cứu xe sát hạch."}

    delimiter = "&" if "?" in api_url else "?"
    query_str = urllib.parse.urlencode({"number": clean_number, "token": api_token})
    target_url = f"{api_url}{delimiter}{query_str}"

    try:
        req_obj = urllib.request.Request(
            target_url,
            headers={"User-Agent": "CameraANPR-System/1.0", "Accept": "application/json"}
        )
        with urllib.request.urlopen(req_obj, timeout=3.5) as response:
            body_text = response.read().decode("utf-8").strip()

            try:
                parsed_data = json.loads(body_text)
            except Exception:
                parsed_data = body_text.strip('"')

            if parsed_data and str(parsed_data).lower() != "null":
                plate_str = str(parsed_data).strip().upper()
                return {
                    "success": True,
                    "plate_number": plate_str,
                    "message": f"Tìm thấy biển số [{plate_str}] cho xe số [{clean_number}]"
                }
            else:
                return {
                    "success": True,
                    "plate_number": None,
                    "message": f"Không tìm thấy biển số cho mã số xe [{clean_number}]"
                }
    except urllib.error.HTTPError as he:
        if he.code == 401:
            return {"success": False, "plate_number": None, "message": "Lỗi 401 Unauthorized: API Token tra cứu xe không đúng hoặc đã hết hạn."}
        elif he.code == 404:
            return {"success": False, "plate_number": None, "message": f"Lỗi 404 Not Found: Không tìm thấy đường dẫn API ({api_url})."}
        return {"success": False, "plate_number": None, "message": f"Lỗi từ máy chủ API (HTTP {he.code}): {he.reason}"}
    except urllib.error.URLError as ue:
        return {"success": False, "plate_number": None, "message": f"Không thể kết nối đến máy chủ API: {ue.reason}"}
    except Exception as e:
        return {"success": False, "plate_number": None, "message": f"Lỗi khi tra cứu biển số: {str(e)}"}

from disk_worker import (
    dispatch_vehicle_log_update_webhook,
    dispatch_vehicle_log_delete_webhook,
    dispatch_vehicle_log_restore_webhook
)
from websocket_manager import websocket_manager

@router.put("/{log_id}", response_model=VehicleLogResponse)
def update_vehicle_log(
    log_id: int,
    payload: VehicleLogUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(manager_or_admin)
):
    """Chỉnh sửa thông tin biển số xe hoặc trạng thái (Quyền Quản Lý / Admin)"""
    log_item = db.query(VehicleLog).filter(VehicleLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi nhận dạng.")

    # IDOR Check: Quản lý chỉ được sửa log của camera được cấp phép
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        if log_item.camera_id not in allowed_ids:
            raise HTTPException(status_code=403, detail="Bạn không có quyền chỉnh sửa sự kiện của camera này.")
    
    old_plate = log_item.plate_number
    old_view = log_item.vehicle_view
    old_type = log_item.vehicle_type

    # Lưu vết bản ghi gốc trước lần sửa đầu tiên
    if not getattr(log_item, "is_edited", False):
        log_item.original_plate_number = old_plate
        log_item.original_vehicle_view = old_view

    if payload.plate_number is not None:
        log_item.plate_number = payload.plate_number.strip().upper()
    if payload.vehicle_view is not None:
        log_item.vehicle_view = payload.vehicle_view.strip().lower()
    if payload.vehicle_type is not None:
        log_item.vehicle_type = payload.vehicle_type.strip().lower()
    if payload.summary is not None:
        log_item.summary = payload.summary.strip() if payload.summary.strip() else None
    if payload.action_status is not None:
        log_item.action_status = payload.action_status.strip().upper()
    if payload.alert_level is not None:
        log_item.alert_level = payload.alert_level.strip().lower()
    if payload.vehicle_classification is not None:
        log_item.vehicle_classification = payload.vehicle_classification.strip().upper()

    log_item.is_edited = True
    log_item.updated_at = datetime.utcnow()
    log_item.updated_by = current_user.username if current_user else "admin"

    # Gọi Webhook đồng bộ cập nhật tới đối tác (nếu có cấu hình webhook cho hướng chụp)
    webhook_res = dispatch_vehicle_log_update_webhook(
        log_item=log_item,
        old_plate=old_plate,
        old_view=old_view,
        old_type=old_type,
        updated_by=log_item.updated_by,
        db=db
    )
    if webhook_res:
        if webhook_res.get("sync_status") == "PENDING_SYNC":
            log_item.sync_status = "PENDING_SYNC"
            log_item.sync_error = webhook_res.get("message")
        else:
            log_item.sync_status = "SYNCED"
            log_item.last_sync_at = datetime.utcnow()
            log_item.sync_error = None
            if webhook_res.get("vehicle_classification"):
                log_item.vehicle_classification = webhook_res["vehicle_classification"]
            if webhook_res.get("action_status"):
                log_item.action_status = webhook_res["action_status"]
            if webhook_res.get("summary"):
                log_item.summary = webhook_res["summary"]
            if webhook_res.get("alert_level"):
                log_item.alert_level = webhook_res["alert_level"]
            if webhook_res.get("action_result_raw"):
                log_item.action_result_raw = webhook_res["action_result_raw"]

    db.commit()
    db.refresh(log_item)

    cam = db.query(Camera).filter(Camera.id == log_item.camera_id).first()
    res = VehicleLogResponse.model_validate(log_item)
    res.camera_name = cam.camera_name if cam else f"Cam #{log_item.camera_id}"
    res.image_full_path = f"/static/captures/{log_item.image_full_path}"
    res.image_plate_path = f"/static/captures/{log_item.image_plate_path}"
    res.original_image_full_path = f"/static/captures/{log_item.original_image_full_path}" if log_item.original_image_full_path else None
    res.original_image_plate_path = f"/static/captures/{log_item.original_image_plate_path}" if log_item.original_image_plate_path else None
    res.video_path = f"/static/captures/{log_item.video_path}" if log_item.video_path else None

    # Phát thông báo WebSocket tới tất cả client Web
    try:
        ws_payload = {
            "event": "vehicle_updated",
            "data": {
                "id": log_item.id,
                "camera_id": log_item.camera_id,
                "camera_name": res.camera_name,
                "plate_number": log_item.plate_number,
                "vehicle_view": log_item.vehicle_view,
                "vehicle_type": log_item.vehicle_type,
                "confidence_score": log_item.confidence_score,
                "zone_code": log_item.zone_code,
                "action_status": log_item.action_status,
                "vehicle_classification": log_item.vehicle_classification,
                "alert_level": log_item.alert_level,
                "summary": log_item.summary,
                "detected_at": log_item.detected_at.strftime("%Y-%m-%d %H:%M:%S"),
                "is_edited": True,
                "original_plate_number": log_item.original_plate_number,
                "updated_by": log_item.updated_by,
                "sync_status": log_item.sync_status
            }
        }
        websocket_manager.broadcast_sync(ws_payload)
    except Exception:
        pass

    return res

@router.post("/{log_id}/recapture-images", response_model=VehicleLogResponse)
def recapture_vehicle_log_images(
    log_id: int,
    payload: RecaptureImageRequest,
    db: Session = Depends(get_db),
    current_user=Depends(admin_only)
):
    """
    Chỉ Admin: Cập nhật lại ảnh toàn cảnh chụp từ clip 10s và ảnh crop khung bao xe thủ công.
    Ảnh tự động chụp gốc ban đầu được giữ nguyên (không xóa) vào original_image_full_path / original_image_plate_path.
    """
    log_item = db.query(VehicleLog).filter(VehicleLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi nhận dạng.")

    raw_b64 = (payload.full_image_base64 or "").strip()
    if not raw_b64:
        raise HTTPException(status_code=400, detail="Dữ liệu ảnh toàn cảnh không được để trống.")
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]

    try:
        img_bytes = base64.b64decode(raw_b64)
        np_arr = np.frombuffer(img_bytes, dtype=np.uint8)
        full_img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Dữ liệu ảnh base64 không hợp lệ: {e}")

    if full_img is None or full_img.size == 0:
        raise HTTPException(status_code=400, detail="Không thể giải mã hình ảnh đã chụp.")

    img_h, img_w = full_img.shape[:2]

    # Cắt ảnh theo tọa độ crop chuẩn hóa (0..1), nếu không có hoặc quá nhỏ thì lấy toàn khung
    crop_img = full_img
    if payload.crop_box is not None:
        cb = payload.crop_box
        x1 = max(0, min(img_w - 1, int(round(cb.x * img_w))))
        y1 = max(0, min(img_h - 1, int(round(cb.y * img_h))))
        x2 = max(x1 + 1, min(img_w, int(round((cb.x + cb.width) * img_w))))
        y2 = max(y1 + 1, min(img_h, int(round((cb.y + cb.height) * img_h))))
        if (x2 - x1) >= 10 and (y2 - y1) >= 10:
            crop_img = full_img[y1:y2, x1:x2]

    # Xác định thư mục lưu (ưu tiên cùng thư mục với ảnh gốc của sự kiện)
    rel_dir = ""
    if log_item.image_full_path:
        rel_dir = os.path.dirname(log_item.image_full_path.replace("\\", "/")).strip("/")
    if not rel_dir:
        dt_ref = log_item.detected_at or datetime.utcnow()
        rel_dir = f"{dt_ref.strftime('%Y/%m/%d')}/cam_{log_item.camera_id}"

    abs_dir = os.path.join(settings.CAPTURES_DIR, *rel_dir.split("/"))
    os.makedirs(abs_dir, exist_ok=True)

    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
    full_filename = f"recap_{log_id}_{ts_tag}_full.webp"
    crop_filename = f"recap_{log_id}_{ts_tag}_crop.webp"

    abs_full_path = os.path.join(abs_dir, full_filename)
    abs_crop_path = os.path.join(abs_dir, crop_filename)

    webp_quality = getattr(settings, "WEBP_QUALITY", 85)
    ok_full = cv2.imwrite(abs_full_path, full_img, [cv2.IMWRITE_WEBP_QUALITY, webp_quality])
    ok_crop = cv2.imwrite(abs_crop_path, crop_img, [cv2.IMWRITE_WEBP_QUALITY, webp_quality])
    if not ok_full or not ok_crop:
        raise HTTPException(status_code=500, detail="Không thể lưu file ảnh mới lên ổ đĩa.")

    # Bảo toàn ảnh tự động chụp gốc (chỉ lưu vết lần đầu, tuyệt đối không xóa file cũ)
    if not log_item.original_image_full_path:
        log_item.original_image_full_path = log_item.image_full_path
    if not log_item.original_image_plate_path:
        log_item.original_image_plate_path = log_item.image_plate_path

    log_item.image_full_path = f"{rel_dir}/{full_filename}"
    log_item.image_plate_path = f"{rel_dir}/{crop_filename}"
    log_item.is_edited = True
    log_item.updated_at = datetime.utcnow()
    log_item.updated_by = current_user.username if current_user else "admin"

    db.commit()
    db.refresh(log_item)

    cam = db.query(Camera).filter(Camera.id == log_item.camera_id).first()
    res = VehicleLogResponse.model_validate(log_item)
    res.camera_name = cam.camera_name if cam else f"Cam #{log_item.camera_id}"
    res.image_full_path = f"/static/captures/{log_item.image_full_path}"
    res.image_plate_path = f"/static/captures/{log_item.image_plate_path}"
    res.original_image_full_path = f"/static/captures/{log_item.original_image_full_path}" if log_item.original_image_full_path else None
    res.original_image_plate_path = f"/static/captures/{log_item.original_image_plate_path}" if log_item.original_image_plate_path else None
    res.video_path = f"/static/captures/{log_item.video_path}" if log_item.video_path else None

    try:
        websocket_manager.broadcast_sync({
            "event": "vehicle_updated",
            "data": {
                "id": log_item.id,
                "camera_id": log_item.camera_id,
                "camera_name": res.camera_name,
                "plate_number": log_item.plate_number,
                "vehicle_view": log_item.vehicle_view,
                "vehicle_type": log_item.vehicle_type,
                "image_full_path": res.image_full_path,
                "image_plate_path": res.image_plate_path,
                "original_image_full_path": res.original_image_full_path,
                "original_image_plate_path": res.original_image_plate_path,
                "is_edited": True,
                "updated_by": log_item.updated_by,
                "detected_at": log_item.detected_at.strftime("%Y-%m-%d %H:%M:%S")
            }
        })
    except Exception:
        pass

    return res

@router.get("/trash/count")
def get_trash_count(
    db: Session = Depends(get_db),
    current_user = Depends(admin_only)
):
    """Lấy số lượng sự kiện đang ở trong thùng rác (Chỉ Admin)"""
    count = db.query(VehicleLog).filter(VehicleLog.is_deleted == True).count()
    return {"count": count}

@router.delete("/trash/empty")
def empty_trash_bin(
    db: Session = Depends(get_db),
    current_user = Depends(admin_only)
):
    """Xóa vĩnh viễn toàn bộ sự kiện trong thùng rác khỏi CSDL (Chỉ Admin, KHÔNG gọi webhook)"""
    deleted_count = db.query(VehicleLog).filter(VehicleLog.is_deleted == True).delete()
    db.commit()
    return {"success": True, "deleted_count": deleted_count}

@router.post("/trash/batch-restore")
def batch_restore_vehicle_logs(
    payload: BatchDeleteLogsRequest,
    db: Session = Depends(get_db),
    current_user = Depends(admin_only)
):
    """Khôi phục hàng loạt sự kiện từ Thùng Rác (Chỉ Admin)"""
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Danh sách ID sự kiện cần khôi phục không được để trống.")

    logs = db.query(VehicleLog).filter(
        VehicleLog.id.in_(payload.log_ids),
        VehicleLog.is_deleted == True
    ).all()
    if not logs:
        return {"success": True, "restored_count": 0, "message": "Không có sự kiện nào hợp lệ trong Thùng Rác để khôi phục."}

    username = current_user.username if current_user else "admin"
    restored_count = 0
    restored_ids = []

    for log_item in logs:
        log_item.is_deleted = False
        log_item.deleted_at = None
        log_item.deleted_by = None
        restored_count += 1
        restored_ids.append(log_item.id)

        try:
            webhook_res = dispatch_vehicle_log_restore_webhook(log_item, username, db)
            if webhook_res:
                if webhook_res.get("sync_status") == "PENDING_SYNC":
                    log_item.sync_status = "PENDING_SYNC"
                    log_item.sync_error = webhook_res.get("message")
                else:
                    log_item.sync_status = "SYNCED"
                    log_item.last_sync_at = datetime.utcnow()
                    log_item.sync_error = None
                    if webhook_res.get("vehicle_classification"):
                        log_item.vehicle_classification = webhook_res["vehicle_classification"]
                    if webhook_res.get("action_status"):
                        log_item.action_status = webhook_res["action_status"]
                    if webhook_res.get("summary"):
                        log_item.summary = webhook_res["summary"]
                    if webhook_res.get("alert_level"):
                        log_item.alert_level = webhook_res["alert_level"]
                    if webhook_res.get("action_result_raw"):
                        log_item.action_result_raw = webhook_res["action_result_raw"]
        except Exception:
            pass

    db.commit()

    # Phát thông báo WebSocket
    try:
        websocket_manager.broadcast_sync({
            "event": "vehicle_batch_restored",
            "data": {
                "restored_count": restored_count,
                "ids": restored_ids
            }
        })
    except Exception:
        pass

    return {
        "success": True,
        "restored_count": restored_count,
        "message": f"Đã khôi phục thành công {restored_count} sự kiện từ Thùng Rác."
    }

@router.post("/trash/batch-permanent-delete")
def batch_permanent_delete_vehicle_logs(
    payload: BatchDeleteLogsRequest,
    db: Session = Depends(get_db),
    current_user = Depends(admin_only)
):
    """Xóa vĩnh viễn hàng loạt sự kiện trong Thùng Rác khỏi CSDL (Chỉ Admin, KHÔNG gọi webhook)"""
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Danh sách ID sự kiện cần xóa vĩnh viễn không được để trống.")

    logs = db.query(VehicleLog).filter(
        VehicleLog.id.in_(payload.log_ids),
        VehicleLog.is_deleted == True
    ).all()
    if not logs:
        return {"success": True, "deleted_count": 0, "message": "Không tìm thấy sự kiện nào trong Thùng Rác để xóa vĩnh viễn."}

    deleted_count = 0
    deleted_ids = []
    for log_item in logs:
        deleted_ids.append(log_item.id)
        db.delete(log_item)
        deleted_count += 1

    db.commit()

    # Phát thông báo WebSocket
    try:
        websocket_manager.broadcast_sync({
            "event": "vehicle_batch_permanently_deleted",
            "data": {
                "deleted_count": deleted_count,
                "ids": deleted_ids
            }
        })
    except Exception:
        pass

    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": f"Đã xóa vĩnh viễn {deleted_count} sự kiện khỏi cơ sở dữ liệu."
    }

@router.post("/batch-delete")
def batch_delete_vehicle_logs(
    payload: BatchDeleteLogsRequest,
    db: Session = Depends(get_db),
    current_user = Depends(manager_or_admin)
):
    """Xóa hàng loạt sự kiện (Xóa mềm / Chuyển vào Thùng Rác & gọi Webhook DELETE)"""
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Danh sách ID sự kiện cần xóa không được để trống.")

    query = db.query(VehicleLog).filter(
        VehicleLog.id.in_(payload.log_ids),
        VehicleLog.is_deleted == False
    )
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        query = query.filter(VehicleLog.camera_id.in_(allowed_ids))
    logs = query.all()
    if not logs:
        return {"success": True, "deleted_count": 0, "message": "Không có sự kiện nào hợp lệ để xóa."}

    now_utc = datetime.utcnow()
    username = current_user.username if current_user else "admin"

    deleted_count = 0
    deleted_ids = []
    for log_item in logs:
        log_item.is_deleted = True
        log_item.deleted_at = now_utc
        log_item.deleted_by = username
        deleted_count += 1
        deleted_ids.append(log_item.id)

        try:
            dispatch_vehicle_log_delete_webhook(log_item, username, db)
        except Exception:
            pass

    db.commit()

    # Phát thông báo WebSocket
    try:
        websocket_manager.broadcast_sync({
            "event": "vehicle_batch_deleted",
            "data": {
                "deleted_count": deleted_count,
                "ids": deleted_ids
            }
        })
    except Exception:
        pass

    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": f"Đã chuyển {deleted_count} sự kiện đã chọn vào Thùng Rác thành công."
    }

@router.delete("/{log_id}")
def delete_vehicle_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(manager_or_admin)
):
    """Xóa lần 1 (Xóa mềm / Soft Delete): Đánh dấu đã xóa, chuyển vào thùng rác & gọi Webhook DELETE"""
    log_item = db.query(VehicleLog).filter(VehicleLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi nhận dạng.")

    # IDOR Check: Quản lý chỉ được sửa log của camera được cấp phép
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        if log_item.camera_id not in allowed_ids:
            raise HTTPException(status_code=403, detail="Bạn không có quyền chỉnh sửa sự kiện của camera này.")
    
    log_item.is_deleted = True
    log_item.deleted_at = datetime.utcnow()
    log_item.deleted_by = current_user.username if current_user else "admin"
    db.commit()
    db.refresh(log_item)

    # Kích hoạt gọi Webhook DELETE sang API (nếu camera có bật sự kiện DELETE)
    try:
        dispatch_vehicle_log_delete_webhook(log_item, log_item.deleted_by, db)
    except Exception:
        pass

    # Phát thông báo WebSocket tới tất cả client
    try:
        websocket_manager.broadcast_sync({
            "event": "vehicle_deleted",
            "data": {
                "id": log_id,
                "plate_number": log_item.plate_number
            }
        })
    except Exception:
        pass

    return {"success": True, "message": f"Đã chuyển sự kiện xe {log_item.plate_number} vào thùng rác."}

@router.post("/{log_id}/restore", response_model=VehicleLogResponse)
def restore_vehicle_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(admin_only)
):
    """Khôi phục sự kiện từ thùng rác & gọi Webhook RESTORE (Chỉ Admin)"""
    log_item = db.query(VehicleLog).filter(VehicleLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi nhận dạng.")

    # IDOR Check: Quản lý chỉ được sửa log của camera được cấp phép
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        if log_item.camera_id not in allowed_ids:
            raise HTTPException(status_code=403, detail="Bạn không có quyền chỉnh sửa sự kiện của camera này.")

    log_item.is_deleted = False
    log_item.deleted_at = None
    log_item.deleted_by = None
    db.commit()
    db.refresh(log_item)

    # Kích hoạt gọi Webhook RESTORE sang API để đối soát lại kế hoạch mới nhất
    try:
        webhook_res = dispatch_vehicle_log_restore_webhook(log_item, current_user.username if current_user else "admin", db)
        if webhook_res:
            if webhook_res.get("sync_status") == "PENDING_SYNC":
                log_item.sync_status = "PENDING_SYNC"
                log_item.sync_error = webhook_res.get("message")
            else:
                log_item.sync_status = "SYNCED"
                log_item.last_sync_at = datetime.utcnow()
                log_item.sync_error = None
                if webhook_res.get("vehicle_classification"):
                    log_item.vehicle_classification = webhook_res["vehicle_classification"]
                if webhook_res.get("action_status"):
                    log_item.action_status = webhook_res["action_status"]
                if webhook_res.get("summary"):
                    log_item.summary = webhook_res["summary"]
                if webhook_res.get("alert_level"):
                    log_item.alert_level = webhook_res["alert_level"]
                if webhook_res.get("action_result_raw"):
                    log_item.action_result_raw = webhook_res["action_result_raw"]
            db.commit()
            db.refresh(log_item)
    except Exception:
        pass

    cam = db.query(Camera).filter(Camera.id == log_item.camera_id).first()
    res = VehicleLogResponse.model_validate(log_item)
    res.camera_name = cam.camera_name if cam else f"Cam #{log_item.camera_id}"
    res.image_full_path = f"/static/captures/{log_item.image_full_path}"
    res.image_plate_path = f"/static/captures/{log_item.image_plate_path}"
    res.original_image_full_path = f"/static/captures/{log_item.original_image_full_path}" if log_item.original_image_full_path else None
    res.original_image_plate_path = f"/static/captures/{log_item.original_image_plate_path}" if log_item.original_image_plate_path else None
    res.video_path = f"/static/captures/{log_item.video_path}" if log_item.video_path else None

    # Phát thông báo WebSocket vehicle_restored
    try:
        websocket_manager.broadcast_sync({
            "event": "vehicle_restored",
            "data": {
                "id": log_item.id,
                "camera_id": log_item.camera_id,
                "camera_name": res.camera_name,
                "plate_number": log_item.plate_number,
                "action_status": log_item.action_status,
                "vehicle_classification": log_item.vehicle_classification,
                "summary": log_item.summary,
                "sync_status": log_item.sync_status,
                "detected_at": log_item.detected_at.strftime("%Y-%m-%d %H:%M:%S")
            }
        })
    except Exception:
        pass

    return res

@router.delete("/{log_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
def permanent_delete_vehicle_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(admin_only)
):
    """Xóa vĩnh viễn sự kiện khỏi CSDL (Chỉ Admin, KHÔNG gọi webhook nữa)"""
    log_item = db.query(VehicleLog).filter(VehicleLog.id == log_id).first()
    if not log_item:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi nhận dạng.")

    # IDOR Check: Quản lý chỉ được sửa log của camera được cấp phép
    if current_user.role != UserRoleEnum.ADMIN.value:
        allowed_ids = [c.id for c in current_user.allowed_cameras] if current_user.allowed_cameras else []
        if log_item.camera_id not in allowed_ids:
            raise HTTPException(status_code=403, detail="Bạn không có quyền chỉnh sửa sự kiện của camera này.")

    db.delete(log_item)
    db.commit()
    return None
