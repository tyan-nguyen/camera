import c_env_helper
import os
import time
import threading
import logging
import socket
import cv2
if hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
import numpy as np

from typing import Any, Dict, List, Optional
from datetime import datetime

from database import SessionLocal
from models import Camera, CameraFunctionEnum
from ai_pipeline import AIPipelineEngine
from disk_worker import AsyncDiskWorker
from video_recorder import video_recorder_manager
from event_video_manager import event_video_manager
from person_schedule_manager import person_schedule_manager

logger = logging.getLogger(__name__)

def strip_accents(text: str) -> str:
    """Loại bỏ dấu tiếng Việt khi vẽ chữ bằng OpenCV cv2.putText để tránh bị ký tự hỏi chấm ??"""
    import unicodedata
    if not text:
        return ""
    text = unicodedata.normalize('NFD', text)
    text = ''.join(c for c in text if unicodedata.category(c) != 'Mn')
    return text.replace('đ', 'd').replace('Đ', 'D')

def sanitize_rtsp_url(url: str) -> str:
    """Tự động mã hóa ký tự @ trong mật khẩu (%40) để tránh lỗi 'Unable to open RTSP for listening' của FFmpeg"""
    if not isinstance(url, str) or not url.startswith("rtsp://"):
        return url
    import re
    import urllib.parse
    match = re.match(r'^rtsp://([^:]+):(.+)@([^@]+)$', url)
    if match:
        user, pwd, host_path = match.groups()
        encoded_pwd = urllib.parse.quote(urllib.parse.unquote(pwd), safe='')
        return f"rtsp://{user}:{encoded_pwd}@{host_path}"
    return url

class CameraThread(threading.Thread):
    def __init__(
        self, 
        camera_id: int, 
        camera_name: str, 
        rtsp_url: str, 
        target_fps: int, 
        ai_engine: AIPipelineEngine, 
        disk_worker: AsyncDiskWorker, 
        detection_zone: Optional[str] = None,
        camera_function: str = "ANPR",
        is_recording: bool = False,
        person_in_direction: str = "TOP_TO_BOTTOM",
        person_direction_filter: str = "BOTH",
        person_cooldown_seconds: int = 15,
        person_identify_enabled: bool = False,
        person_event_type_ids: Optional[List[int]] = None,
    ):
        super().__init__(daemon=True)
        self.camera_id = camera_id
        self.camera_name = camera_name
        self.rtsp_url = rtsp_url
        self.target_fps = target_fps if target_fps > 0 else 6
        self.ai_engine = ai_engine
        self.disk_worker = disk_worker
        self.detection_zone = detection_zone
        self.camera_function = camera_function or "ANPR"
        self.is_recording = bool(is_recording)
        self.person_in_direction = person_in_direction or "TOP_TO_BOTTOM"
        self.person_direction_filter = person_direction_filter or "BOTH"
        self.person_cooldown_seconds = max(1, int(person_cooldown_seconds if person_cooldown_seconds is not None else 15))
        self.person_identify_enabled = bool(person_identify_enabled)
        self.person_event_type_ids: List[int] = list(person_event_type_ids or [])
        self._last_person_active: Optional[bool] = None
        self._active_person_event: Optional[Dict[str, Any]] = None
        self.stop_requested = threading.Event()
        self.latest_frame: Optional[np.ndarray] = self._generate_connecting_frame()
        self.frame_lock = threading.Lock()

        # Luồng Grabber chuyên trách (Non-blocking RTSP Grabber & Auto-reconnect)
        self.raw_frame_lock = threading.Lock()
        self.latest_raw_frame: Optional[np.ndarray] = None
        self.last_frame_received_time: float = 0.0
        self.last_rec_push_time: float = 0.0
        self.last_event_push_time: float = 0.0
        self.has_new_frame: bool = False
        self.grabber_thread: Optional[threading.Thread] = None

        # Cache đệm ảnh JPEG đã nén để tránh lặp lại cv2.imencode gây lag/tranh chấp khóa
        self._cached_thumb_jpeg: Optional[bytes] = None
        self._cached_thumb_time: float = 0.0
        self._cached_full_jpeg: Optional[bytes] = None
        self._cached_full_time: float = 0.0

        # Khởi động recorder nếu bật lưu
        if self.is_recording:
            video_recorder_manager.start_recorder(self.camera_id, self.camera_name, self.target_fps)

        # Khởi tạo Rolling Pre-Buffer cho video clip sự kiện (-5s)
        event_video_manager.init_camera_buffer(self.camera_id, self.target_fps)

    def set_recording_state(self, is_recording: bool):
        """Bật/Tắt chế độ lưu video trực tiếp mà không ngắt luồng live stream"""
        self.is_recording = bool(is_recording)
        if self.is_recording:
            video_recorder_manager.start_recorder(self.camera_id, self.camera_name, self.target_fps)
            logger.info(f"[{self.camera_name}] Hot-enabled video recording.")
        else:
            video_recorder_manager.stop_recorder(self.camera_id)
            logger.info(f"[{self.camera_name}] Hot-disabled video recording.")

    def set_detection_zone(self, new_zone: Optional[str]):
        """Cập nhật vùng khoanh ROI trực tiếp trong thời gian thực"""
        self.detection_zone = new_zone
        logger.info(f"[{self.camera_name}] Updated detection zone ROI: {new_zone}")

    def set_person_event_type_ids(self, event_type_ids: Optional[List[int]]):
        """Cập nhật danh sách loại sự kiện giám sát người tức thì"""
        self.person_event_type_ids = list(event_type_ids or [])
        self._last_person_active = None
        logger.info(f"[{self.camera_name}] Updated person_event_type_ids: {self.person_event_type_ids}")

    def update_runtime_config(
        self, 
        camera_name: str, 
        target_fps: int, 
        camera_function: str, 
        detection_zone: Optional[str] = None,
        is_recording: bool = False,
        person_in_direction: str = "TOP_TO_BOTTOM",
        person_direction_filter: str = "BOTH",
        person_cooldown_seconds: int = 15,
        person_identify_enabled: bool = False,
        person_event_type_ids: Optional[List[int]] = None,
    ):
        """Cập nhật cấu hình runtime tức thì mà không cần khởi động lại kết nối RTSP/OpenCV"""
        self.camera_name = camera_name
        self.target_fps = target_fps if target_fps > 0 else 6
        self.camera_function = camera_function or "ANPR"
        self.detection_zone = detection_zone
        self.person_in_direction = person_in_direction or "TOP_TO_BOTTOM"
        self.person_direction_filter = person_direction_filter or "BOTH"
        self.person_cooldown_seconds = max(1, int(person_cooldown_seconds if person_cooldown_seconds is not None else 15))
        self.person_identify_enabled = bool(person_identify_enabled)
        if person_event_type_ids is not None:
            self.person_event_type_ids = list(person_event_type_ids)
        self._last_person_active = None
        self.set_recording_state(is_recording)
        event_video_manager.init_camera_buffer(self.camera_id, self.target_fps)
        logger.info(f"[{self.camera_name}] Hot-reloaded runtime config: FPS={self.target_fps}, Func={self.camera_function}, Rec={self.is_recording}, EventTypes={self.person_event_type_ids}")

    def _grabber_loop(self):
        """
        Luồng chuyên trách kết nối, đọc RTSP và tự động phục hồi kết nối (Dedicated Grabber & Auto-reconnect).
        TOÀN BỘ vòng đời của cv2.VideoCapture (mở, đọc, đóng) được quản lý 100% trên DUY NHẤT luồng này.
        -> Loại bỏ hoàn toàn lỗi Access Violation / Segmentation Fault do xung đột giải phóng con trỏ C++ FFmpeg đa luồng khi rớt mạng!
        """
        if self.rtsp_url.isdigit():
            stream_src = int(self.rtsp_url)
            is_usb = True
        else:
            stream_src = sanitize_rtsp_url(self.rtsp_url)
            is_usb = False

        while not self.stop_requested.is_set():
            if is_usb:
                cap = cv2.VideoCapture(stream_src)
            else:
                # Timeout 5 giây để ngắt và giải phóng kịp thời khi camera/router mất tín hiệu
                params = [
                    cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                    cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
                ]
                cap = cv2.VideoCapture(stream_src, cv2.CAP_FFMPEG, params)

            if not cap.isOpened():
                reason = f"Khong the mo luong RTSP ({self.rtsp_url})"
                logger.warning(f"[{self.camera_name}] {reason}")
                frame = self._generate_offline_status_frame(reason)
                with self.frame_lock:
                    self.latest_frame = frame.copy()
                try:
                    cap.release()
                except Exception:
                    pass
                time.sleep(3.0)
                continue

            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            logger.info(f"[{self.camera_name}] RTSP Stream connected successfully.")
            self.last_frame_received_time = time.time()

            while not self.stop_requested.is_set():
                try:
                    ret, frame = cap.read()
                    if not ret or frame is None:
                        logger.warning(f"[{self.camera_name}] Mat luong tin hieu tu camera ({self.rtsp_url}), dang ket noi lai...")
                        break

                    now_ts = time.time()
                    frame_interval = 1.0 / self.target_fps

                    # 1. Ghi hình video phân đoạn MP4 trực tiếp từ luồng đọc (không bị AI làm chậm/nghẽn)
                    if self.is_recording:
                        if now_ts - self.last_rec_push_time >= frame_interval - 0.003:
                            self.last_rec_push_time = now_ts
                            video_recorder_manager.push_frame(self.camera_id, frame)

                    # 2. Đẩy khung hình vào Rolling Pre-Buffer phục vụ trích xuất clip sự kiện (-5s đến +5s)
                    if now_ts - self.last_event_push_time >= frame_interval - 0.003:
                        self.last_event_push_time = now_ts
                        event_video_manager.push_camera_frame(self.camera_id, frame)

                    with self.raw_frame_lock:
                        self.latest_raw_frame = frame
                        self.last_frame_received_time = now_ts
                        self.has_new_frame = True
                except Exception as e:
                    logger.warning(f"[{self.camera_name}] Grabber exception: {e}")
                    break

            # Giải phóng cap an toàn trên chính luồng grabber (khi cap.read đã kết thúc)
            try:
                cap.release()
            except Exception as e:
                logger.debug(f"[{self.camera_name}] cap.release note: {e}")

            if not self.stop_requested.is_set():
                time.sleep(2.5)

    def _draw_zone_overlay(self, frame: np.ndarray) -> np.ndarray:
        """Vẽ lớp phủ vùng khoanh ROI (Detection Zone) & trạng thái lịch sự kiện người lên video live"""
        if self.camera_function == CameraFunctionEnum.SURVEILLANCE.value:
            return frame

        # Vẽ vùng ROI nếu có
        if self.detection_zone:
            try:
                from ai_pipeline import parse_detection_zone
                h, w = frame.shape[:2]
                pts = parse_detection_zone(self.detection_zone, w, h)
                if pts is not None and len(pts) >= 3:
                    x_min = max(0, int(np.min(pts[:, 0])))
                    y_min = max(0, int(np.min(pts[:, 1])))
                    x_max = min(w, int(np.max(pts[:, 0])))
                    y_max = min(h, int(np.max(pts[:, 1])))
                    if x_max > x_min and y_max > y_min:
                        sub_roi = frame[y_min:y_max, x_min:x_max]
                        sub_overlay = sub_roi.copy()
                        sub_pts = pts - np.array([x_min, y_min])
                        cv2.fillPoly(sub_overlay, [sub_pts], (0, 200, 80))
                        cv2.addWeighted(sub_overlay, 0.20, sub_roi, 0.80, 0, sub_roi)
                    cv2.polylines(frame, [pts], isClosed=True, color=(0, 255, 128), thickness=2)
                    for p in pts:
                        cv2.circle(frame, (int(p[0]), int(p[1])), 4, (255, 255, 255), -1)
                    top_pt = pts[0]
                    cv2.putText(frame, "VUNG KHOANH ROI", (max(10, int(top_pt[0])), max(25, int(top_pt[1]) - 8)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 255, 128), 1, cv2.LINE_AA)
            except Exception:
                pass

        # Vẽ trạng thái Lịch Sự Kiện Giám Sát Người (nếu camera có gán loại sự kiện)
        if self.person_event_type_ids and self.camera_function in (
            CameraFunctionEnum.PERSON_DETECTION.value,
            CameraFunctionEnum.PERSON_PRESENCE.value,
            CameraFunctionEnum.ANPR_AND_PERSON.value,
        ):
            try:
                if self._last_person_active is False:
                    label = "TAM DUNG QUET NGUOI (NGOAI LICH SU KIEN)"
                    bg_color = (30, 60, 120)
                    txt_color = (120, 210, 255)
                elif self._active_person_event:
                    ev_title = strip_accents(self._active_person_event.get("title") or "")[:36]
                    label = f"SU KIEN: {ev_title}"
                    bg_color = (20, 90, 40)
                    txt_color = (120, 255, 170)
                else:
                    label = ""
                if label:
                    cv2.rectangle(frame, (10, 10), (min(frame.shape[1] - 10, 18 + len(label) * 8), 34), bg_color, -1)
                    cv2.putText(frame, label, (16, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.44, txt_color, 1, cv2.LINE_AA)
            except Exception:
                pass
        return frame

    def _generate_connecting_frame(self) -> np.ndarray:
        img = np.zeros((360, 640, 3), dtype=np.uint8)
        img[:, :] = [20, 30, 45]
        cv2.rectangle(img, (10, 10), (630, 350), (220, 140, 40), 2)
        cv2.circle(img, (40, 40), 10, (255, 180, 50), -1)

        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        ascii_name = strip_accents(self.camera_name)

        if self.camera_function == "SURVEILLANCE":
            func_badge = "QUAN SAT (CCTV)"
        elif self.camera_function == "PERSON_DETECTION":
            func_badge = "NHAN DIEN NGUOI"
        elif self.camera_function == "PERSON_PRESENCE":
            func_badge = "PHAT HIEN NGUOI"
        elif self.camera_function == "ANPR_AND_PERSON":
            func_badge = "BIEN SO + NGUOI"
        else:
            func_badge = "DOC BIEN SO (ANPR)"
        cv2.putText(img, f"CAMERA - {ascii_name} [{func_badge}]", (60, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)
        cv2.putText(img, "DANG KET NOI LUONG RTSP...", (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 50), 2)
        cv2.putText(img, "Vui long cho 3 - 5 giay de nap hinh anh...", (30, 170), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)
        cv2.putText(img, f"Time: {now_str} | ID: {self.camera_id}", (30, 325), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1)
        return img

    def _generate_offline_status_frame(self, reason: str) -> np.ndarray:
        img = np.zeros((360, 640, 3), dtype=np.uint8)
        img[:, :] = [25, 25, 30]

        cv2.rectangle(img, (10, 10), (630, 350), (40, 40, 180), 2)
        cv2.circle(img, (40, 40), 10, (0, 0, 220), -1)

        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        ascii_name = strip_accents(self.camera_name)

        cv2.putText(img, f"CAMERA OFFLINE - {ascii_name}", (60, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 255), 2)
        cv2.putText(img, "TRANG THAI: KHONG KET NOI DUOC (NO CONNECTION)", (30, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (50, 50, 255), 2)
        cv2.putText(img, "Ly do / Error:", (30, 160), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)
        cv2.putText(img, f"- {reason}", (30, 190), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 200, 255), 1)
        cv2.putText(img, "- Kiem tra cap mang & Dia chi IP RTSP", (30, 230), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1)
        cv2.putText(img, "- Kiem tra Tai khoan / Mat khau Camera IP", (30, 255), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1)
        cv2.putText(img, f"Time: {now_str} | ID: {self.camera_id}", (30, 325), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (120, 120, 120), 1)
        return img

    def run(self):
        logger.info(f"Starting camera thread for [{self.camera_name}] (ID: {self.camera_id}, Type: {self.camera_function}, Rec: {self.is_recording}) RTSP: {self.rtsp_url}")
        frame_interval = 1.0 / self.target_fps
        last_processed_time = time.time()

        # Khởi chạy luồng Grabber chuyên trách
        self.grabber_thread = threading.Thread(
            target=self._grabber_loop,
            name=f"Grabber-Cam{self.camera_id}",
            daemon=True
        )
        self.grabber_thread.start()

        while not self.stop_requested.is_set():
            loop_start = time.time()

            # Kiểm tra mất luồng tín hiệu (> 7 giây không nhận được frame từ grabber)
            if loop_start - self.last_frame_received_time > 7.0:
                reason = f"Mat ket noi hoac camera offline ({self.rtsp_url})"
                frame = self._generate_offline_status_frame(reason)
                with self.frame_lock:
                    self.latest_frame = frame.copy()
                time.sleep(0.2)
                continue

            raw_frame = None
            with self.raw_frame_lock:
                if self.has_new_frame and self.latest_raw_frame is not None:
                    raw_frame = self.latest_raw_frame
                    self.has_new_frame = False

            if raw_frame is None:
                time.sleep(0.01)
                continue

            # 1. Tạo khung hình hiển thị Live Dashboard (ghi video và pre-buffer sự kiện đã được xử lý mượt mà ở _grabber_loop)
            display_frame = self._draw_zone_overlay(raw_frame.copy())
            with self.frame_lock:
                self.latest_frame = display_frame

            # 3. AI Nhận dạng biển số xe & Phát hiện người
            ai_modes = (
                CameraFunctionEnum.ANPR.value,
                CameraFunctionEnum.PERSON_DETECTION.value,
                CameraFunctionEnum.PERSON_PRESENCE.value,
                CameraFunctionEnum.ANPR_AND_PERSON.value,
            )
            if self.camera_function in ai_modes:
                if loop_start - last_processed_time >= frame_interval:
                    last_processed_time = loop_start

                    # Kiểm tra Lịch Sự Kiện Giám Sát Người (nếu camera thuộc chế độ có nhận diện người)
                    effective_function = self.camera_function
                    active_person_event = None
                    if self.camera_function in (
                        CameraFunctionEnum.PERSON_DETECTION.value,
                        CameraFunctionEnum.PERSON_PRESENCE.value,
                        CameraFunctionEnum.ANPR_AND_PERSON.value,
                    ):
                        person_active, active_person_event = person_schedule_manager.get_active_event(
                            self.person_event_type_ids
                        )
                        self._active_person_event = active_person_event
                        if self._last_person_active is True and not person_active:
                            self.ai_engine.reset_person_tracker(self.camera_id)
                            logger.info(f"[{self.camera_name}] Ngoài khung giờ sự kiện -> Tạm dừng nhận diện người (chỉ xem live).")
                        elif self._last_person_active is False and person_active:
                            ev_name = active_person_event.get("title") if active_person_event else "24/7"
                            logger.info(f"[{self.camera_name}] Kích hoạt nhận diện người theo lịch: {ev_name}")
                        self._last_person_active = person_active

                        if not person_active:
                            if self.camera_function == CameraFunctionEnum.ANPR_AND_PERSON.value:
                                effective_function = CameraFunctionEnum.ANPR.value
                            else:
                                effective_function = None

                    if effective_function:
                        events = self.ai_engine.process_frame_events(
                            camera_id=self.camera_id,
                            frame=raw_frame,
                            detection_zone=self.detection_zone,
                            camera_function=effective_function,
                            person_in_direction=self.person_in_direction,
                            person_direction_filter=self.person_direction_filter,
                            person_cooldown_seconds=self.person_cooldown_seconds,
                            person_identify_enabled=self.person_identify_enabled,
                        )
                        for idx_ev, event in enumerate(events):
                            cat = event.get("event_category", "VEHICLE")
                            if cat == "PERSON":
                                event_token = f"evt_per_{self.camera_id}_{int(time.time() * 1000)}_{idx_ev}"
                                event["event_token"] = event_token
                                if active_person_event:
                                    event["monitoring_event_id"] = active_person_event.get("id")
                                    event["monitoring_event_title"] = active_person_event.get("title")
                                rel_video = event_video_manager.trigger_event_clip(
                                    camera_id=self.camera_id,
                                    event_token=event_token,
                                    plate_number=f"PERSON_{event.get('direction', 'APPEAR')}",
                                    detected_at=datetime.now(),
                                    log_type="person",
                                )
                                event["expected_video_path"] = rel_video
                                self.disk_worker.enqueue_event(event)
                            else:
                                event_token = f"evt_veh_{self.camera_id}_{int(time.time() * 1000)}_{idx_ev}"
                                event["event_token"] = event_token
                                rel_video = event_video_manager.trigger_event_clip(
                                    camera_id=self.camera_id,
                                    event_token=event_token,
                                    plate_number=event.get("plate_number", "UNKNOWN"),
                                    detected_at=datetime.now(),
                                    log_type="vehicle",
                                )
                                event["expected_video_path"] = rel_video
                                self.disk_worker.enqueue_event(event)

            # Điều tiết nhịp theo target_fps để CPU không chạy quá tải vô ích
            elapsed = time.time() - loop_start
            sleep_needed = frame_interval - elapsed
            if sleep_needed > 0.002:
                time.sleep(sleep_needed)

        # Chờ grabber thread kết thúc an toàn khi stop_requested
        if self.grabber_thread and self.grabber_thread.is_alive():
            self.grabber_thread.join(timeout=3.0)

        # Dừng luồng recorder khi camera thread dừng
        video_recorder_manager.stop_recorder(self.camera_id)
        logger.info(f"Stopped camera thread for [{self.camera_name}] (ID: {self.camera_id})")

    def get_latest_frame_jpeg(self, width: Optional[int] = None, quality: int = 75, overlay: bool = True) -> Optional[bytes]:
        """
        Nén ảnh JPEG từ khung hình mới nhất.
        Hỗ trợ:
        - width: Tự động scale nhỏ kích thước (ví dụ 640 cho thumbnail Web Grid) giúp giảm 85% băng thông mạng.
        - quality: Tùy chỉnh chất lượng nén JPEG (mặc định 75%).
        - Cache đệm RAM ngắn hạn (150ms - 200ms) tránh chạy cv2.imencode lặp đi lặp lại khi có nhiều request đồng thời.
        """
        now = time.time()
        
        # 1. Trường hợp yêu cầu ảnh thumbnail (width <= 640): dùng cache 200ms (chỉ cache nếu có overlay mặc định)
        if width and width <= 640:
            if overlay and self._cached_thumb_jpeg and (now - self._cached_thumb_time < 0.20):
                return self._cached_thumb_jpeg
            
            with self.frame_lock:
                target_src = self.latest_frame if overlay else (self.latest_raw_frame if self.latest_raw_frame is not None else self.latest_frame)
                if target_src is None:
                    return None
                frame_to_encode = target_src
                h, orig_w = frame_to_encode.shape[:2]
                if orig_w > width:
                    new_h = int(h * (width / orig_w))
                    frame_to_encode = cv2.resize(frame_to_encode, (width, new_h), interpolation=cv2.INTER_AREA)
                ret, buffer = cv2.imencode('.jpg', frame_to_encode, [int(cv2.IMWRITE_JPEG_QUALITY), max(40, min(quality, 85))])
                if ret:
                    encoded = buffer.tobytes()
                    self._cached_thumb_jpeg = encoded
                    self._cached_thumb_time = now
                    return encoded
                return None

        # 2. Trường hợp Full Resolution snapshot: dùng cache 150ms
        if self._cached_full_jpeg and (now - self._cached_full_time < 0.15):
            return self._cached_full_jpeg

        with self.frame_lock:
            target_src = self.latest_frame if overlay else (self.latest_raw_frame if self.latest_raw_frame is not None else self.latest_frame)
            if target_src is None:
                return None
            frame_to_encode = target_src
            ret, buffer = cv2.imencode('.jpg', frame_to_encode, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
            if ret:
                encoded = buffer.tobytes()
                self._cached_full_jpeg = encoded
                self._cached_full_time = now
                return encoded
            return None

    def stop(self):
        self.stop_requested.set()
        video_recorder_manager.stop_recorder(self.camera_id)

class DynamicStreamManager:
    def __init__(self, ai_engine: AIPipelineEngine, disk_worker: AsyncDiskWorker):
        self.ai_engine = ai_engine
        self.disk_worker = disk_worker
        self.threads: Dict[int, CameraThread] = {}
        self.lock = threading.Lock()

    def start_all_active_cameras(self):
        """Khởi động toàn bộ camera active từ Database"""
        db = SessionLocal()
        try:
            cameras = db.query(Camera).filter(Camera.is_active == True).all()
            logger.info(f"Found {len(cameras)} active camera(s) in DB.")
            for cam in cameras:
                self.start_camera(
                    camera_id=cam.id, 
                    camera_name=cam.camera_name, 
                    rtsp_url=cam.rtsp_url, 
                    target_fps=cam.target_fps, 
                    detection_zone=cam.detection_zone,
                    camera_function=cam.camera_function or "ANPR",
                    is_recording=bool(cam.is_recording),
                    person_in_direction=getattr(cam, "person_in_direction", None) or "TOP_TO_BOTTOM",
                    person_direction_filter=getattr(cam, "person_direction_filter", None) or "BOTH",
                    person_cooldown_seconds=cam.person_cooldown_seconds if getattr(cam, "person_cooldown_seconds", None) is not None else 15,
                    person_identify_enabled=bool(getattr(cam, "person_identify_enabled", False)),
                    person_event_type_ids=[et.id for et in (getattr(cam, "person_event_types", None) or [])],
                )
        finally:
            db.close()

    def start_camera(
        self, 
        camera_id: int, 
        camera_name: str, 
        rtsp_url: str, 
        target_fps: int, 
        detection_zone: Optional[str] = None,
        camera_function: str = "ANPR",
        is_recording: bool = False,
        person_in_direction: str = "TOP_TO_BOTTOM",
        person_direction_filter: str = "BOTH",
        person_cooldown_seconds: int = 15,
        person_identify_enabled: bool = False,
        person_event_type_ids: Optional[List[int]] = None,
    ):
        with self.lock:
            if camera_id in self.threads:
                self.stop_camera_nolock(camera_id)

            thread = CameraThread(
                camera_id=camera_id,
                camera_name=camera_name,
                rtsp_url=rtsp_url,
                target_fps=target_fps,
                ai_engine=self.ai_engine,
                disk_worker=self.disk_worker,
                detection_zone=detection_zone,
                camera_function=camera_function,
                is_recording=is_recording,
                person_in_direction=person_in_direction,
                person_direction_filter=person_direction_filter,
                person_cooldown_seconds=person_cooldown_seconds,
                person_identify_enabled=person_identify_enabled,
                person_event_type_ids=person_event_type_ids,
            )
            self.threads[camera_id] = thread
            thread.start()

    def update_camera_runtime(
        self, 
        camera_id: int, 
        camera_name: str, 
        rtsp_url: str, 
        target_fps: int, 
        detection_zone: Optional[str] = None,
        camera_function: str = "ANPR",
        is_active: bool = True,
        is_recording: bool = False,
        person_in_direction: str = "TOP_TO_BOTTOM",
        person_direction_filter: str = "BOTH",
        person_cooldown_seconds: int = 15,
        person_identify_enabled: bool = False,
        person_event_type_ids: Optional[List[int]] = None,
    ):
        """Cập nhật thông tin camera: hot-reload nếu rtsp_url không đổi, hoặc khởi động lại trong background"""
        with self.lock:
            existing_thread = self.threads.get(camera_id)
            if not is_active:
                if existing_thread:
                    self.stop_camera_nolock(camera_id)
                return

            # Nếu camera đang chạy và RTSP URL giữ nguyên -> Hot-reload tức thì!
            if existing_thread and existing_thread.is_alive() and existing_thread.rtsp_url == rtsp_url:
                existing_thread.update_runtime_config(
                    camera_name=camera_name,
                    target_fps=target_fps,
                    camera_function=camera_function,
                    detection_zone=detection_zone,
                    is_recording=is_recording,
                    person_in_direction=person_in_direction,
                    person_direction_filter=person_direction_filter,
                    person_cooldown_seconds=person_cooldown_seconds,
                    person_identify_enabled=person_identify_enabled,
                    person_event_type_ids=person_event_type_ids,
                )
                return

        # Nếu RTSP URL thay đổi hoặc camera đang tắt/chưa chạy -> Khởi động lại trong background thread riêng
        def _restart_bg():
            self.start_camera(
                camera_id=camera_id,
                camera_name=camera_name,
                rtsp_url=rtsp_url,
                target_fps=target_fps,
                detection_zone=detection_zone,
                camera_function=camera_function,
                is_recording=is_recording,
                person_in_direction=person_in_direction,
                person_direction_filter=person_direction_filter,
                person_cooldown_seconds=person_cooldown_seconds,
                person_identify_enabled=person_identify_enabled,
                person_event_type_ids=person_event_type_ids,
            )
        threading.Thread(target=_restart_bg, daemon=True).start()

    def update_camera_person_event_types(self, camera_id: int, event_type_ids: List[int]):
        with self.lock:
            thread = self.threads.get(camera_id)
            if thread and thread.is_alive():
                thread.set_person_event_type_ids(event_type_ids)

    def set_camera_recording(self, camera_id: int, is_recording: bool):
        """Bật/Tắt chế độ ghi hình cho camera đang chạy"""
        with self.lock:
            thread = self.threads.get(camera_id)
            if thread and thread.is_alive():
                thread.set_recording_state(is_recording)
            else:
                if is_recording:
                    logger.warning(f"Camera ID {camera_id} is not running, recording flag will apply when camera starts.")
                else:
                    video_recorder_manager.stop_recorder(camera_id)

    def update_camera_detection_zone(self, camera_id: int, new_zone: Optional[str]):
        with self.lock:
            if camera_id in self.threads:
                self.threads[camera_id].set_detection_zone(new_zone)

    def stop_camera(self, camera_id: int):
        with self.lock:
            self.stop_camera_nolock(camera_id)

    def stop_camera_nolock(self, camera_id: int):
        if camera_id in self.threads:
            thread = self.threads.pop(camera_id)
            thread.stop()
        video_recorder_manager.stop_recorder(camera_id)

    def _create_default_offline_jpeg(self, cam_name: str, reason: str) -> bytes:
        img = np.zeros((360, 640, 3), dtype=np.uint8)
        img[:, :] = [25, 25, 30]
        cv2.rectangle(img, (10, 10), (630, 350), (40, 40, 180), 2)
        cv2.circle(img, (40, 40), 10, (0, 0, 220), -1)
        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        ascii_name = strip_accents(cam_name)
        cv2.putText(img, f"CAMERA OFFLINE - {ascii_name}", (60, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 255), 2)
        cv2.putText(img, "TRANG THAI: KHONG KET NOI DUOC (NO CONNECTION)", (30, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (50, 50, 255), 2)
        cv2.putText(img, "Ly do / Error:", (30, 160), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)
        cv2.putText(img, f"- {reason}", (30, 190), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 200, 255), 1)
        cv2.putText(img, "- Kiem tra cap mang & Dia chi IP RTSP", (30, 230), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1)
        cv2.putText(img, "- Kiem tra Tai khoan / Mat khau Camera IP", (30, 255), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1)
        cv2.putText(img, f"Time: {now_str}", (30, 325), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (120, 120, 120), 1)
        ret, buf = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        return buf.tobytes() if ret else b''

    def get_camera_snapshot(self, camera_id: int, width: Optional[int] = None, quality: int = 75, overlay: bool = True) -> bytes:
        thread = self.threads.get(camera_id)
        if thread:
            img_bytes = thread.get_latest_frame_jpeg(width=width, quality=quality, overlay=overlay)
            if img_bytes:
                return img_bytes
            return self._create_default_offline_jpeg(thread.camera_name, "Dang ket noi luong RTSP...")
        return self._create_default_offline_jpeg(f"Camera #{camera_id}", "Camera chua duoc bat hoac khong ton tai")

    def stop_all(self):
        with self.lock:
            for cam_id, thread in list(self.threads.items()):
                thread.stop()
                thread.join(timeout=0.2)
            self.threads.clear()
            video_recorder_manager.stop_all()
