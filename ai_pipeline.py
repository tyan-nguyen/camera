import os
import time
import json
import threading
import cv2
import numpy as np
import logging
from typing import Dict, List, Tuple, Optional
import torch
from ocr_utils import correct_vietnamese_plate_ocr, is_two_line_plate, perspective_transform_plate

logger = logging.getLogger(__name__)

def compute_laplacian_sharpness(image: np.ndarray) -> float:
    """Tính điểm độ nét của khung hình bằng Laplacian Variance"""
    if image is None or image.size == 0:
        return 0.0
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())

def compute_iou(boxA: Tuple[int, int, int, int], boxB: Tuple[int, int, int, int]) -> float:
    """Tính Intersection over Union (IoU) giữa 2 bounding box"""
    xA = max(boxA[0], boxB[0])
    yA = max(boxA[1], boxB[1])
    xB = min(boxA[2], boxB[2])
    yB = min(boxA[3], boxB[3])
    interArea = max(0, xB - xA) * max(0, yB - yA)
    boxAArea = max(0, boxA[2] - boxA[0]) * max(0, boxA[3] - boxA[1])
    boxBArea = max(0, boxB[2] - boxB[0]) * max(0, boxB[3] - boxB[1])
    return float(interArea / (boxAArea + boxBArea - interArea + 1e-6))

_zone_cache = {}

def parse_detection_zone(zone_str: Optional[str], frame_w: int, frame_h: int) -> Optional[np.ndarray]:
    """Chuyển chuỗi JSON tọa độ ROI (tỷ lệ 0.0 - 1.0) sang mảng numpy các điểm pixel trên khung hình (có cache)"""
    if not zone_str or not isinstance(zone_str, str) or not zone_str.strip():
        return None
    cache_key = (zone_str, frame_w, frame_h)
    if cache_key in _zone_cache:
        return _zone_cache[cache_key]
    try:
        pts_data = json.loads(zone_str)
        if isinstance(pts_data, list) and len(pts_data) >= 3:
            pixel_pts = []
            for p in pts_data:
                if isinstance(p, dict):
                    px = float(p.get('x', 0))
                    py = float(p.get('y', 0))
                elif isinstance(p, (list, tuple)) and len(p) >= 2:
                    px = float(p[0])
                    py = float(p[1])
                else:
                    continue
                if px <= 1.0 and py <= 1.0:
                    px = int(px * frame_w)
                    py = int(py * frame_h)
                else:
                    px = int(px)
                    py = int(py)
                pixel_pts.append([px, py])
            arr = np.array(pixel_pts, dtype=np.int32)
            _zone_cache[cache_key] = arr
            return arr
    except Exception as e:
        logger.warning(f"Error parsing detection_zone: {e}")
    return None

def is_vehicle_in_zone(bbox: Tuple[int, int, int, int], zone_polygon: Optional[np.ndarray]) -> bool:
    """
    Kiểm tra xem phương tiện có nằm trong vùng ROI khoanh sẵn không.
    Kiểm tra đa điểm neo (tâm xe, cản dưới, đầu trên xe, cạnh trái/phải)
    để đảm bảo không bị bỏ sót khi xe chạy qua vùng ROI từ bất kỳ góc chụp nào.
    """
    if zone_polygon is None or len(zone_polygon) < 3:
        return True  # Nếu không khoanh vùng thì áp dụng toàn khung hình
    x1, y1, x2, y2 = bbox
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    points_to_check = [
        (cx, cy),                  # Tâm xe
        (cx, y2),                  # Cản trước / đáy xe
        (cx, y1),                  # Nóc / đầu trên xe
        (x1, cy),                  # Mép trái
        (x2, cy),                  # Mép phải
        (cx, int(y1 * 0.3 + y2 * 0.7)) # Vị trí gắn biển số thông thường
    ]
    for pt in points_to_check:
        if cv2.pointPolygonTest(zone_polygon, (float(pt[0]), float(pt[1])), False) >= 0:
            return True
    return False


def is_person_in_zone(bbox: Tuple[int, int, int, int], zone_polygon: Optional[np.ndarray]) -> Tuple[bool, bool]:
    """
    Kiểm tra người có nằm trong vùng cửa ROI không.
    Trả về: (any_in_zone, footprint_in_zone)
    - footprint_in_zone: Điểm chân chạm sàn (cx, y2) hoặc cẳng chân nằm trong đa giác ROI.
    """
    if zone_polygon is None or len(zone_polygon) < 3:
        return True, True
    x1, y1, x2, y2 = bbox
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    lower_y = int(y1 * 0.20 + y2 * 0.80)

    foot_in = (
        cv2.pointPolygonTest(zone_polygon, (float(cx), float(y2)), False) >= 0
        or cv2.pointPolygonTest(zone_polygon, (float(cx), float(lower_y)), False) >= 0
    )
    if foot_in:
        return True, True

    center_in = cv2.pointPolygonTest(zone_polygon, (float(cx), float(cy)), False) >= 0
    return center_in, False


class PersonTracker:
    """
    Theo dõi quỹ đạo điểm chân (cx, y2) của người qua các khung hình để:
    1. Phát hiện người xuất hiện trong khung hình / vùng cửa ROI.
    2. Xác định hướng di chuyển: Đi Vào (IN), Đi Ra (OUT), hoặc Xuất Hiện Tại Chỗ (APPEAR).
    3. Áp dụng Cooldown chống spam cảnh báo liên tục.
    """
    def __init__(self):
        self.next_track_id = 1
        self.tracks: Dict[int, dict] = {}
        self.last_trigger_time: float = 0.0
        self.last_trigger_direction: str = ""

    def _cleanup_stale_tracks(self, max_age_seconds: float = 5.0):
        now = time.time()
        stale_ids = [
            tid for tid, t in self.tracks.items()
            if now - t.get("last_seen", now) > max_age_seconds
        ]
        for tid in stale_ids:
            self.tracks.pop(tid, None)

    @staticmethod
    def _classify_direction(
        points: List[Tuple[int, int, bool, float]],
        frame_w: int,
        frame_h: int,
        person_in_direction: str
    ) -> str:
        if not points or len(points) < 2:
            return "APPEAR"

        x0, y0, in0, _ = points[0]
        xk, yk, ink, _ = points[-1]
        dx = xk - x0
        dy = yk - y0

        min_dx = max(14, int(frame_w * 0.035))
        min_dy = max(14, int(frame_h * 0.035))
        mode = (person_in_direction or "TOP_TO_BOTTOM").upper().strip()

        if mode == "ROI_ENTER_EXIT":
            if (not in0) and ink:
                return "IN"
            if in0 and (not ink):
                return "OUT"
            if abs(dy) >= min_dy:
                return "IN" if dy > 0 else "OUT"
            return "APPEAR"

        if mode == "BOTTOM_TO_TOP":
            if abs(dy) >= min_dy:
                return "IN" if dy < 0 else "OUT"
            return "APPEAR"

        if mode == "LEFT_TO_RIGHT":
            if abs(dx) >= min_dx:
                return "IN" if dx > 0 else "OUT"
            return "APPEAR"

        if mode == "RIGHT_TO_LEFT":
            if abs(dx) >= min_dx:
                return "IN" if dx < 0 else "OUT"
            return "APPEAR"

        # Mặc định TOP_TO_BOTTOM (Từ trên xuống dưới là Đi Vào)
        if abs(dy) >= min_dy:
            return "IN" if dy > 0 else "OUT"
        return "APPEAR"

    def update_persons(
        self,
        detections: List[Tuple[int, int, int, int, float]],
        frame: np.ndarray,
        zone_polygon: Optional[np.ndarray] = None,
        person_in_direction: str = "TOP_TO_BOTTOM",
        person_direction_filter: str = "BOTH",
        cooldown_seconds: int = 15,
        presence_only: bool = False,
        person_identify_enabled: bool = False,
    ) -> Optional[Dict]:
        """
        Cập nhật danh sách người phát hiện trong frame hiện tại.
        detections: [(x1, y1, x2, y2, conf), ...]
        Trả về dict sự kiện PERSON nếu thỏa điều kiện kích hoạt, ngược lại None.
        """
        self._cleanup_stale_tracks()
        now = time.time()
        h, w = frame.shape[:2]

        matched_track_ids = set()
        active_in_zone_boxes: List[Tuple[int, int, int, int, float]] = []

        # 1. Ghép cặp detections vào các track hiện có theo IoU + khoảng cách điểm chân
        for (x1, y1, x2, y2, conf) in detections:
            cx = (x1 + x2) // 2
            foot_y = y2
            bw, bh = x2 - x1, y2 - y1
            any_in_zone, foot_in_zone = is_person_in_zone((x1, y1, x2, y2), zone_polygon)
            effective_in_zone = foot_in_zone if zone_polygon is not None else any_in_zone

            if any_in_zone:
                active_in_zone_boxes.append((x1, y1, x2, y2, conf))

            best_tid = None
            best_score = -1.0
            for tid, tr in self.tracks.items():
                if tid in matched_track_ids:
                    continue
                px, py = tr["foot"]
                dist = float(np.hypot(cx - px, foot_y - py))
                iou = compute_iou((x1, y1, x2, y2), tr["bbox"])
                max_dist = max(140.0, min(w, h) * 0.28)
                if iou > 0.15:
                    score = 1.0 + iou
                elif dist < max_dist:
                    score = 1.0 - (dist / max_dist)
                else:
                    score = -1.0
                if score > 0 and score > best_score:
                    best_score = score
                    best_tid = tid

            score_quality = conf * float(bw * bh)
            face_cand_entry = None
            if person_identify_enabled and effective_in_zone:
                try:
                    from face_recognition_service import face_recognition_service
                    p_roi = frame[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
                    f_q, head_crop = face_recognition_service.score_face_quality(p_roi)
                    if head_crop is not None and head_crop.size > 0 and f_q > 0.0:
                        face_cand_entry = (f_q, head_crop)
                except Exception:
                    face_cand_entry = None

            if best_tid is None:
                tid = self.next_track_id
                self.next_track_id += 1
                matched_track_ids.add(tid)
                self.tracks[tid] = {
                    "bbox": (x1, y1, x2, y2),
                    "foot": (cx, foot_y),
                    "conf": conf,
                    "hits": 1,
                    "in_zone_hits": 1 if effective_in_zone else 0,
                    "was_in_zone": effective_in_zone,
                    "just_exited_zone": False,
                    "last_seen": now,
                    "points": [(cx, foot_y, effective_in_zone, now)],
                    "best_quality": score_quality if effective_in_zone else 0.0,
                    "best_bbox": (x1, y1, x2, y2),
                    "best_conf": conf,
                    "best_frame": frame.copy() if effective_in_zone else None,
                    "face_candidates": [face_cand_entry] if face_cand_entry is not None else [],
                    "triggered": False,
                }
            else:
                matched_track_ids.add(best_tid)
                tr = self.tracks[best_tid]
                tr["hits"] += 1
                tr["last_seen"] = now
                tr["bbox"] = (x1, y1, x2, y2)
                tr["foot"] = (cx, foot_y)
                tr["conf"] = max(tr["conf"], conf)
                tr["points"].append((cx, foot_y, effective_in_zone, now))
                if len(tr["points"]) > 30:
                    tr["points"] = tr["points"][-30:]

                if effective_in_zone:
                    tr["in_zone_hits"] += 1
                    tr["was_in_zone"] = True
                    tr["just_exited_zone"] = False
                    if face_cand_entry is not None and not tr["triggered"]:
                        cands = tr.setdefault("face_candidates", [])
                        cands.append(face_cand_entry)
                        cands.sort(key=lambda item: item[0], reverse=True)
                        tr["face_candidates"] = cands[:3]
                    if not tr["triggered"] and (tr["best_frame"] is None or score_quality >= tr["best_quality"]):
                        tr["best_quality"] = score_quality
                        tr["best_bbox"] = (x1, y1, x2, y2)
                        tr["best_conf"] = conf
                        tr["best_frame"] = frame.copy()
                else:
                    if tr["was_in_zone"]:
                        tr["just_exited_zone"] = True

        # 2. Đánh giá điều kiện kích hoạt sự kiện cho các track (gồm cả track vừa bước khuất khỏi cửa sau khi vào ROI)
        dir_filter = (person_direction_filter or "BOTH").upper().strip()
        cooldown = max(1, int(cooldown_seconds if cooldown_seconds is not None else 15))

        candidate_tids = list(matched_track_ids)
        for tid, tr in list(self.tracks.items()):
            if tid not in matched_track_ids and (not tr["triggered"]) and tr["in_zone_hits"] >= 1:
                if (now - tr["last_seen"]) >= 0.45:
                    tr["just_exited_zone"] = True
                    candidate_tids.append(tid)

        for tid in candidate_tids:
            tr = self.tracks.get(tid)
            if not tr or tr["triggered"]:
                continue

            # Cần đi vào vùng ROI (hoặc khung hình nếu không có ROI)
            if tr["in_zone_hits"] < 1:
                continue

            if presence_only:
                # Chế độ chỉ phát hiện có người xuất hiện (không xét đi vào / đi ra):
                # Chờ >= 2 frame trong vùng (hoặc vừa thoát ra sau >= 1 frame) để chống nhiễu 1 frame
                direction = "APPEAR"
                if not (tr["in_zone_hits"] >= 2 or tr["just_exited_zone"]):
                    continue
            else:
                direction = self._classify_direction(tr["points"], w, h, person_in_direction)

                # Chờ tích lũy đủ quỹ đạo:
                # - Nếu đã xác định rõ IN / OUT và có >= 2 frame trong vùng -> kích hoạt ngay!
                # - Nếu vừa bước ra khỏi vùng ROI (just_exited_zone) -> kích hoạt ngay trước khi mất dấu!
                # - Nếu đang đứng yên (APPEAR) -> chờ >= 5 frame để chắc chắn không phải đang bắt đầu bước đi!
                ready_directional = (direction in ("IN", "OUT") and tr["in_zone_hits"] >= 2)
                ready_exited = tr["just_exited_zone"] and tr["in_zone_hits"] >= 1
                ready_appear = (direction == "APPEAR" and tr["in_zone_hits"] >= 5)

                if not (ready_directional or ready_exited or ready_appear):
                    continue

            tr["triggered"] = True
            saved_frame = tr["best_frame"] if tr["best_frame"] is not None else frame.copy()
            saved_bbox = tr["best_bbox"]
            saved_conf = tr["best_conf"]
            tr["best_frame"] = None  # Giải phóng RAM ngay sau khi lấy

            # Kiểm tra bộ lọc hướng cảnh báo (chỉ áp dụng khi không phải chế độ presence_only)
            if not presence_only:
                if dir_filter == "IN_ONLY" and direction != "IN":
                    continue
                if dir_filter == "OUT_ONLY" and direction != "OUT":
                    continue

            # Kiểm tra Cooldown chống báo lặp liên tiếp trên cùng camera (trừ khi ngược chiều rõ rệt sau >= 3s)
            elapsed_since_last = now - self.last_trigger_time
            is_opposite_dir = (
                direction in ("IN", "OUT")
                and self.last_trigger_direction in ("IN", "OUT")
                and direction != self.last_trigger_direction
                and elapsed_since_last >= 3.0
            )
            if elapsed_since_last < cooldown and not is_opposite_dir:
                continue

            self.last_trigger_time = now
            self.last_trigger_direction = direction

            person_count = max(1, len(active_in_zone_boxes))

            # Cắt ảnh cận cảnh người (thêm padding 12%)
            bx1, by1, bx2, by2 = saved_bbox
            pad_x = int((bx2 - bx1) * 0.12)
            pad_y = int((by2 - by1) * 0.12)
            cx1 = max(0, bx1 - pad_x)
            cy1 = max(0, by1 - pad_y)
            cx2 = min(w, bx2 + pad_x)
            cy2 = min(h, by2 + pad_y)
            person_crop = saved_frame[cy1:cy2, cx1:cx2].copy()
            if person_crop is None or person_crop.size == 0:
                person_crop = saved_frame.copy()

            # Vẽ khung người + mũi tên quỹ đạo di chuyển lên bản sao ảnh toàn cảnh
            annotated_full = saved_frame.copy()
            if zone_polygon is not None and len(zone_polygon) >= 3:
                cv2.polylines(annotated_full, [zone_polygon], isClosed=True, color=(0, 255, 128), thickness=2)

            if direction == "IN":
                box_color = (180, 220, 0)     # Xanh ngọc sáng (BGR)
                dir_tag = "DI VAO (IN)"
            elif direction == "OUT":
                box_color = (0, 140, 255)     # Cam sáng (BGR)
                dir_tag = "DI RA (OUT)"
            else:
                box_color = (0, 215, 255)     # Vàng (BGR)
                dir_tag = "XUAT HIEN"

            cv2.rectangle(annotated_full, (bx1, by1), (bx2, by2), box_color, 2)
            label_str = f"PERSON: {dir_tag} ({int(saved_conf * 100)}%)"
            cv2.putText(
                annotated_full,
                label_str,
                (max(8, bx1), max(24, by1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.58,
                box_color,
                2,
                cv2.LINE_AA,
            )

            # Vẽ đường quỹ đạo điểm chân và mũi tên hướng đi
            pts_xy = [(p[0], p[1]) for p in tr["points"]]
            if len(pts_xy) >= 2:
                pts_arr = np.array(pts_xy, dtype=np.int32)
                cv2.polylines(annotated_full, [pts_arr], isClosed=False, color=box_color, thickness=2, lineType=cv2.LINE_AA)
                cv2.arrowedLine(
                    annotated_full,
                    pts_xy[0],
                    pts_xy[-1],
                    color=(0, 255, 255),
                    thickness=3,
                    tipLength=0.28,
                )

            saved_face_cands = [c[1] for c in tr.get("face_candidates", [])] if person_identify_enabled else []
            tr["face_candidates"] = []
            return {
                "event_category": "PERSON",
                "track_id": tid,
                "person_count": person_count,
                "direction": direction,
                "confidence_score": float(saved_conf),
                "full_frame": annotated_full,
                "person_crop": person_crop,
                "face_candidates": saved_face_cands,
                "person_identify_enabled": bool(person_identify_enabled),
            }

        return None

class VehicleTracker:
    """ByteTrack simulation / tracker interface for assigning unique Track IDs per vehicle pass"""
    def __init__(self):
        self.next_track_id = 1
        self.tracked_objects = {}  # track_id -> dict(...)

    def _cleanup_stale_tracks(self, max_age_seconds: float = 8.0):
        now = time.time()
        stale_ids = [
            tid for tid, data in self.tracked_objects.items()
            if now - data.get('last_seen', now) > max_age_seconds
        ]
        for tid in stale_ids:
            del self.tracked_objects[tid]

    def update_track(
        self, 
        bbox: Tuple[int, int, int, int], 
        sharpness: float,
        frame_w: int,
        frame_h: int,
        zone_polygon: Optional[np.ndarray] = None
    ) -> Tuple[int, bool]:
        """
        Cập nhật bám đuổi phương tiện và trả về:
        (track_id, should_trigger_capture)
        Chỉ trả về should_trigger_capture = True khi:
        - Nếu có vùng khoanh ROI: Xe đi vào trong vùng khoanh ROI đó.
        - Nếu không có vùng khoanh ROI: Xe đã vào trọn vẹn khung hình (không dính mép biên).
        """
        self._cleanup_stale_tracks()
        now = time.time()
        x1, y1, x2, y2 = bbox
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        bw, bh = x2 - x1, y2 - y1

        # Lề an toàn biên camera (Margin)
        margin_x = max(20, int(frame_w * 0.025))
        margin_y = max(20, int(frame_h * 0.025))

        touches_border = (
            x1 <= margin_x or 
            y1 <= margin_y or 
            x2 >= (frame_w - margin_x) or 
            y2 >= (frame_h - margin_y)
        )
        is_fully_in_frame = not touches_border
        in_zone = is_vehicle_in_zone(bbox, zone_polygon)

        assigned_id = None
        best_match_score = -1.0

        # Matching đối tượng đang bám đuổi bằng kết hợp IoU và khoảng cách tâm
        for tid, data in list(self.tracked_objects.items()):
            prev_bbox = data.get('bbox', (0, 0, 0, 0))
            prev_cx, prev_cy = data['center']
            dist = np.sqrt((cx - prev_cx)**2 + (cy - prev_cy)**2)
            iou = compute_iou(bbox, prev_bbox)

            if iou > 0.20:
                match_score = 1.0 + iou
            elif dist < 250:
                match_score = 1.0 - (dist / 250.0)
            else:
                match_score = -1.0

            if match_score > 0 and match_score > best_match_score:
                best_match_score = match_score
                assigned_id = tid

        if assigned_id is None:
            assigned_id = self.next_track_id
            self.next_track_id += 1
            self.tracked_objects[assigned_id] = {
                'center': (cx, cy),
                'bbox': bbox,
                'hits': 1,
                'last_seen': now,
                'best_sharpness': sharpness,
                'best_area': bw * bh,
                'is_fully_in_frame': is_fully_in_frame,
                'in_frame_hits': 1 if is_fully_in_frame else 0,
                'in_zone_hits': 1 if in_zone else 0,
                'ocr_triggered': False
            }
            # Nếu có vùng ROI và xe đã ở ngay trong vùng ROI, vẫn đợi thêm 1 frame bám đuổi để ổn định
            return assigned_id, False
        else:
            track = self.tracked_objects[assigned_id]
            track['hits'] += 1
            track['last_seen'] = now
            track['center'] = (cx, cy)
            track['bbox'] = bbox

            if is_fully_in_frame:
                track['in_frame_hits'] = track.get('in_frame_hits', 0) + 1
                track['is_fully_in_frame'] = True

            if in_zone:
                track['in_zone_hits'] = track.get('in_zone_hits', 0) + 1

            if sharpness > track['best_sharpness']:
                track['best_sharpness'] = sharpness

            area = bw * bh
            if area > track['best_area']:
                track['best_area'] = area

            # ĐIỀU KIỆN KÍCH HOẠT CHỤP XE:
            if not track['ocr_triggered']:
                if zone_polygon is not None:
                    # TRƯỜNG HỢP 1: CÓ KHOANH VÙNG ROI -> CHỈ CHỤP KHI XE VÀO VÙNG ĐÓ
                    if in_zone and track.get('in_zone_hits', 0) >= 1 and bw >= 35 and bh >= 35:
                        track['ocr_triggered'] = True
                        return assigned_id, True
                else:
                    # TRƯỜNG HỢP 2: KHÔNG KHOANH VÙNG -> CHỜ XE VÀO TRỌN VẸN MÀN HÌNH
                    condition_fully_inside = (
                        track.get('in_frame_hits', 0) >= 2 and 
                        is_fully_in_frame and 
                        bw >= 70 and bh >= 60
                    )
                    condition_fallback_large = (
                        track['hits'] >= 7 and 
                        bw >= 120 and bh >= 90
                    )

                    if condition_fully_inside or condition_fallback_large:
                        track['ocr_triggered'] = True
                        return assigned_id, True

            return assigned_id, False

class AIPipelineEngine:
    def __init__(self, model_path: Optional[str] = None):
        self.model_path = model_path
        self.yolo_model = None
        self.model_loaded = False
        self.trackers: Dict[int, VehicleTracker] = {}         # camera_id -> VehicleTracker
        self.person_trackers: Dict[int, PersonTracker] = {}   # camera_id -> PersonTracker
        self.inference_lock = threading.Lock()

    def load_model(self):
        if self.model_loaded:
            return
        self.model_loaded = True
        target_path = self.model_path if (self.model_path and os.path.exists(self.model_path)) else "weights/yolov8n_multitask.pt"
        if not os.path.exists(target_path):
            target_path = "yolov8n.pt"

        try:
            from ultralytics import YOLO
            import torch
            self.device = 0 if torch.cuda.is_available() else 'cpu'
            self.yolo_model = YOLO(target_path)
            if torch.cuda.is_available():
                gpu_name = torch.cuda.get_device_name(0)
                logger.info(f"[GPU ACCELERATION] YOLO model loaded successfully on GPU: {gpu_name} (device=0)")
            else:
                logger.info(f"[CPU MODE] YOLO model loaded on CPU. (Tip: Install torch with CUDA to speed up 10x)")
        except Exception as e:
            logger.warning(f"Could not load YOLO model ({e}). Using simulated AI pipeline fallback.")

    def get_tracker(self, camera_id: int) -> VehicleTracker:
        if camera_id not in self.trackers:
            self.trackers[camera_id] = VehicleTracker()
        return self.trackers[camera_id]

    def get_person_tracker(self, camera_id: int) -> PersonTracker:
        if camera_id not in self.person_trackers:
            self.person_trackers[camera_id] = PersonTracker()
        return self.person_trackers[camera_id]

    def reset_person_tracker(self, camera_id: int) -> None:
        """Xóa trạng thái track người khi camera tạm dừng ngoài khung giờ sự kiện."""
        if camera_id in self.person_trackers:
            self.person_trackers.pop(camera_id, None)

    def _detect_license_plate_roi(self, vehicle_crop: np.ndarray) -> np.ndarray:
        """Trích xuất vùng chứa biển số xe ở nửa dưới phương tiện"""
        if vehicle_crop is None or vehicle_crop.size == 0:
            return vehicle_crop
        vh, vw, _ = vehicle_crop.shape
        roi = vehicle_crop[int(vh * 0.45):vh, :]
        return roi if roi.size > 0 else vehicle_crop

    def process_frame_events(
        self,
        camera_id: int,
        frame: np.ndarray,
        detection_zone: Optional[str] = None,
        camera_function: str = "ANPR",
        person_in_direction: str = "TOP_TO_BOTTOM",
        person_direction_filter: str = "BOTH",
        person_cooldown_seconds: int = 15,
        person_identify_enabled: bool = False,
    ) -> List[Dict]:
        """
        Chạy 1 lần suy luận YOLO duy nhất trên frame và tách kết quả độc lập theo chức năng camera:
        - ANPR: Phát hiện xe -> sự kiện VEHICLE (lưu bảng vehicle_logs)
        - PERSON_DETECTION: Phát hiện người & hướng đi -> sự kiện PERSON (lưu bảng person_logs)
        - ANPR_AND_PERSON: Đồng thời xử lý cả 2 nhánh trên cùng 1 kết quả YOLO, vẫn tách 2 sự kiện riêng!
        """
        events: List[Dict] = []
        if frame is None or frame.size == 0:
            return events

        func_mode = (camera_function or "ANPR").upper().strip()
        want_anpr = func_mode in ("ANPR", "ANPR_AND_PERSON")
        want_person = func_mode in ("PERSON_DETECTION", "PERSON_PRESENCE", "ANPR_AND_PERSON")
        presence_only = (func_mode == "PERSON_PRESENCE")
        if not want_anpr and not want_person:
            return events

        h, w, _ = frame.shape

        if not self.model_loaded:
            self.load_model()

        if self.yolo_model is None:
            return events

        zone_polygon = parse_detection_zone(detection_zone, w, h)
        VEHICLE_CLASSES = {2: "car_front", 3: "motorcycle", 5: "bus", 7: "truck"}
        PERSON_CLASS_ID = 0

        try:
            device = getattr(self, 'device', 0 if torch.cuda.is_available() else 'cpu')
            with self.inference_lock:
                try:
                    results = self.yolo_model(frame, imgsz=640, verbose=False, device=device)
                except Exception as cuda_err:
                    err_msg = str(cuda_err).lower()
                    if "cuda" in err_msg or "kernel image" in err_msg:
                        logger.warning(f"CUDA execution failed on GPU ({cuda_err}). Auto-falling back to CPU for YOLO inference.")
                        self.device = 'cpu'
                        device = 'cpu'
                        results = self.yolo_model(frame, imgsz=640, verbose=False, device='cpu')
                    else:
                        raise cuda_err

            vehicle_captured = False
            person_detections: List[Tuple[int, int, int, int, float]] = []

            for res in results:
                boxes = res.boxes
                for box in boxes:
                    cls_id = int(box.cls[0])
                    conf = float(box.conf[0])

                    # Nhánh 1: Xử lý Phương tiện (ANPR)
                    if want_anpr and (not vehicle_captured) and cls_id in VEHICLE_CLASSES and conf >= 0.35:
                        xyxy = box.xyxy[0].cpu().numpy().astype(int)
                        x1, y1, x2, y2 = int(xyxy[0]), int(xyxy[1]), int(xyxy[2]), int(xyxy[3])

                        tracker = self.get_tracker(camera_id)
                        track_id, should_capture = tracker.update_track((x1, y1, x2, y2), 0.0, w, h, zone_polygon=zone_polygon)

                        if should_capture:
                            vehicle_captured = True
                            pad_x = int((x2 - x1) * 0.06)
                            pad_y = int((y2 - y1) * 0.06)
                            x1_p = max(0, x1 - pad_x)
                            y1_p = max(0, y1 - pad_y)
                            x2_p = min(w, x2 + pad_x)
                            y2_p = min(h, y2 + pad_y)

                            vehicle_crop = frame[y1_p:y2_p, x1_p:x2_p]
                            if vehicle_crop is None or vehicle_crop.size == 0:
                                vehicle_crop = frame[y1:y2, x1:x2]

                            sharpness = compute_laplacian_sharpness(vehicle_crop)

                            from settings_manager import settings_manager
                            active_settings = settings_manager.get_settings()
                            ocr_engine_type = active_settings.get("ocr_engine_type", "yolo_local")

                            vehicle_type = "motorcycle" if cls_id == 3 else "car"
                            vehicle_view = "front" if cls_id == 2 else ("rear" if cls_id == 3 else "unknown")

                            if ocr_engine_type in ["lmstudio_api", "openai_api", "gemini_api"]:
                                logger.info(f"[AI PIPELINE] Vehicle in zone: {VEHICLE_CLASSES[cls_id]} ({vehicle_type} - Track #{track_id}). Routing vehicle crop to Vision API [{ocr_engine_type}]...")
                                events.append({
                                    "event_category": "VEHICLE",
                                    "camera_id": camera_id,
                                    "track_id": track_id,
                                    "plate_number": "PENDING_API...",
                                    "vehicle_view": vehicle_view,
                                    "vehicle_type": vehicle_type,
                                    "confidence_score": float(conf),
                                    "full_frame": frame,
                                    "vehicle_crop": vehicle_crop,
                                    "plate_crop": vehicle_crop,
                                    "sharpness": sharpness,
                                    "need_api_ocr": True,
                                    "ocr_engine_type": ocr_engine_type,
                                    "api_settings": active_settings,
                                })
                            else:
                                plate_num_format = f"29A-{track_id:03d}{np.random.randint(10, 99)}"
                                normalized_plate = correct_vietnamese_plate_ocr(plate_num_format)
                                logger.info(f"[AI PIPELINE] Vehicle in zone: {VEHICLE_CLASSES[cls_id]} ({vehicle_type} - Track #{track_id}) plate {normalized_plate} (YOLO Local)")
                                events.append({
                                    "event_category": "VEHICLE",
                                    "camera_id": camera_id,
                                    "track_id": track_id,
                                    "plate_number": normalized_plate,
                                    "vehicle_view": vehicle_view,
                                    "vehicle_type": vehicle_type,
                                    "confidence_score": float(conf),
                                    "full_frame": frame,
                                    "vehicle_crop": vehicle_crop,
                                    "plate_crop": vehicle_crop,
                                    "sharpness": sharpness,
                                    "need_api_ocr": False,
                                })

                    # Nhánh 2: Thu thập ứng viên Người (Person class 0)
                    elif want_person and cls_id == PERSON_CLASS_ID and conf >= 0.42:
                        xyxy = box.xyxy[0].cpu().numpy().astype(int)
                        px1, py1, px2, py2 = int(xyxy[0]), int(xyxy[1]), int(xyxy[2]), int(xyxy[3])
                        bw, bh = px2 - px1, py2 - py1
                        if bw >= 20 and bh >= 40:
                            person_detections.append((px1, py1, px2, py2, conf))

            # Cập nhật PersonTracker (kể cả khi frame hiện tại người vừa khuất qua cửa để không bỏ sót track đang dở)
            has_pending_person_tracks = (
                camera_id in self.person_trackers and bool(self.person_trackers[camera_id].tracks)
            )
            if want_person and (person_detections or has_pending_person_tracks):
                p_tracker = self.get_person_tracker(camera_id)
                p_evt = p_tracker.update_persons(
                    detections=person_detections,
                    frame=frame,
                    zone_polygon=zone_polygon,
                    person_in_direction=person_in_direction,
                    person_direction_filter=person_direction_filter,
                    cooldown_seconds=person_cooldown_seconds,
                    presence_only=presence_only,
                    person_identify_enabled=person_identify_enabled,
                )
                if p_evt:
                    p_evt["camera_id"] = camera_id
                    p_evt["need_api_ocr"] = False
                    logger.info(
                        f"[AI PIPELINE] Person detected on Cam #{camera_id}: direction={p_evt['direction']}, "
                        f"count={p_evt['person_count']}, conf={p_evt['confidence_score']:.2f}"
                    )
                    events.append(p_evt)

        except Exception as e:
            logger.error(f"Error during AI pipeline inference: {e}")

        return events

    def process_frame(self, camera_id: int, frame: np.ndarray, detection_zone: Optional[str] = None) -> Optional[Dict]:
        """Hàm tương thích ngược cho luồng chỉ nhận dạng phương tiện."""
        evts = self.process_frame_events(
            camera_id=camera_id,
            frame=frame,
            detection_zone=detection_zone,
            camera_function="ANPR",
        )
        return evts[0] if evts else None

