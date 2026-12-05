import json
import logging
import os
import threading
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from config import settings
from database import SessionLocal
from models import KnownPerson, KnownPersonFace, PersonAppearanceCache

logger = logging.getLogger(__name__)

YUNET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
SFACE_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"

YUNET_PATH = os.path.join(settings.BASE_DIR, "weights", "face_detection_yunet_2023mar.onnx")
SFACE_PATH = os.path.join(settings.BASE_DIR, "weights", "face_recognition_sface_2021dec.onnx")

FACE_MATCH_THRESHOLD = 0.38
UNKNOWN_FACE_MIN_SCORE = 0.70
BODY_REID_THRESHOLD = 0.82
BODY_REID_MARGIN = 0.08
BODY_CACHE_TTL_HOURS = 12
MAX_FACES_PER_PERSON = 20


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).flatten()
    norm = float(np.linalg.norm(arr))
    if norm > 1e-8:
        arr = arr / norm
    return arr


def _apply_clahe_bgr(bgr_img: np.ndarray) -> np.ndarray:
    """Cân bằng sáng cục bộ (CLAHE) giúp làm rõ vùng mắt/mặt bị tối bóng khi camera nhìn từ trên cao."""
    lab = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_ch)
    merged = cv2.merge((l_eq, a_ch, b_ch))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def _crop_head_shoulder(person_crop: np.ndarray) -> np.ndarray:
    """Cắt 48% phần trên (đầu - vai), phóng đại nếu quá nhỏ hoặc thu gọn nếu quá lớn (tối ưu 4MP CCTV)."""
    h, w = person_crop.shape[:2]
    head_h = max(min(h, 64), int(h * 0.48))
    head = person_crop[:head_h, :]
    hh, hw = head.shape[:2]
    if hw > 0 and hw < 180:
        scale = min(2.5, 200.0 / float(hw))
        head = cv2.resize(head, (int(hw * scale), int(hh * scale)), interpolation=cv2.INTER_CUBIC)
    elif hw > 480:
        scale = 480.0 / float(hw)
        head = cv2.resize(head, (480, max(32, int(hh * scale))), interpolation=cv2.INTER_AREA)
    return head


def extract_body_appearance(person_crop: Optional[np.ndarray]) -> Optional[np.ndarray]:
    """
    Trích xuất đặc trưng trang phục toàn thân (áo trên + quần dưới, cắt bỏ rìa nền hai bên).
    Dùng cho Short-term Body Re-ID trong ca (12h) khi người quay lưng hoặc cúi mặt.
    """
    if person_crop is None or person_crop.size == 0:
        return None
    h, w = person_crop.shape[:2]
    if h < 48 or w < 24:
        return None

    x1 = int(w * 0.20)
    x2 = max(x1 + 8, int(w * 0.80))
    upper = person_crop[int(h * 0.18):max(int(h * 0.18) + 8, int(h * 0.52)), x1:x2]
    lower = person_crop[int(h * 0.52):max(int(h * 0.52) + 8, int(h * 0.92)), x1:x2]
    if upper.size == 0 or lower.size == 0:
        return None

    parts = []
    for region in (upper, lower):
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        hs_hist = cv2.calcHist([hsv], [0, 1], None, [16, 12], [0, 180, 0, 256]).flatten()
        v_hist = cv2.calcHist([hsv], [2], None, [16], [0, 256]).flatten()
        parts.append(_l2_normalize(hs_hist))
        parts.append(_l2_normalize(v_hist) * 0.5)

    return _l2_normalize(np.concatenate(parts))


class FaceRecognitionService:
    """
    Dịch vụ nhận diện danh tính đa tầng (OpenCV YuNet + SFace + Short-term Body Re-ID):
    - Tầng 1: Tiền xử lý góc cao (đầu-vai + Upscale + CLAHE) + Multi-frame Averaging + Multi-Prototype.
    - Tầng 2: Short-term Body Re-ID (12h) có kiểm tra độ tách biệt (margin) để xử lý quay lưng mà không nhầm đồng phục.
    """

    _instance = None
    _init_lock = threading.RLock()

    def __new__(cls):
        with cls._init_lock:
            if cls._instance is None:
                cls._instance = super(FaceRecognitionService, cls).__new__(cls)
                cls._instance._setup()
            return cls._instance

    def _setup(self):
        self._model_lock = threading.Lock()
        self._cache_lock = threading.RLock()
        self.detector = None
        self.recognizer = None
        self.models_ready = False

        self.person_meta: Dict[int, Dict[str, Any]] = {}
        self.face_vectors: List[Tuple[int, np.ndarray]] = []
        self.centroid_vectors: List[Tuple[int, np.ndarray]] = []
        self.appearance_cache: Dict[int, List[Dict[str, Any]]] = {}
        self._last_auto_cache_at: Dict[int, datetime] = {}

    def ensure_models(self) -> bool:
        if self.models_ready and self.detector is not None and self.recognizer is not None:
            return True
        with self._model_lock:
            if self.models_ready and self.detector is not None and self.recognizer is not None:
                return True
            try:
                os.makedirs(os.path.dirname(YUNET_PATH), exist_ok=True)
                for path, url, min_bytes in (
                    (YUNET_PATH, YUNET_URL, 100_000),
                    (SFACE_PATH, SFACE_URL, 30_000_000),
                ):
                    if not os.path.exists(path) or os.path.getsize(path) < min_bytes:
                        logger.info(f"Downloading OpenCV face model to {path}...")
                        urllib.request.urlretrieve(url, path)

                self.detector = cv2.FaceDetectorYN.create(YUNET_PATH, "", (320, 320), 0.55, 0.3, 5000)
                self.recognizer = cv2.FaceRecognizerSF.create(SFACE_PATH, "")
                self.models_ready = True
                logger.info("FaceRecognitionService (YuNet + SFace) initialized successfully.")
                return True
            except Exception as e:
                logger.warning(f"FaceRecognitionService model init failed: {e}")
                self.models_ready = False
                return False

    def reload_embeddings(self) -> None:
        """Nạp lại kho vector khuôn mặt và bộ nhớ trang phục còn hạn từ MySQL vào RAM."""
        try:
            db = SessionLocal()
            try:
                persons = db.query(KnownPerson).filter(KnownPerson.is_active == True).all()
                meta: Dict[int, Dict[str, Any]] = {}
                per_person_vecs: Dict[int, List[np.ndarray]] = {}
                face_vecs: List[Tuple[int, np.ndarray]] = []

                for p in persons:
                    meta[p.id] = {
                        "id": p.id,
                        "person_code": p.person_code,
                        "full_name": p.full_name,
                        "department": p.department,
                        "group_type": p.group_type or "STAFF",
                        "custom_voice_text": p.custom_voice_text,
                        "avatar_path": p.avatar_path,
                    }
                    for f_row in (p.faces or []):
                        try:
                            vec = _l2_normalize(np.array(json.loads(f_row.embedding_json), dtype=np.float32))
                            if vec.size >= 64:
                                face_vecs.append((p.id, vec))
                                per_person_vecs.setdefault(p.id, []).append(vec)
                        except Exception:
                            continue

                centroids: List[Tuple[int, np.ndarray]] = []
                for pid, vecs in per_person_vecs.items():
                    if vecs:
                        centroids.append((pid, _l2_normalize(np.mean(vecs, axis=0))))

                now = datetime.now()
                app_rows = (
                    db.query(PersonAppearanceCache)
                    .filter(PersonAppearanceCache.expires_at > now)
                    .order_by(PersonAppearanceCache.created_at.desc())
                    .all()
                )
                app_cache: Dict[int, List[Dict[str, Any]]] = {}
                for row in app_rows:
                    if row.person_id not in meta:
                        continue
                    try:
                        vec = _l2_normalize(np.array(json.loads(row.appearance_embedding_json), dtype=np.float32))
                        lst = app_cache.setdefault(row.person_id, [])
                        if len(lst) < 4:
                            lst.append({
                                "embedding": vec,
                                "expires_at": row.expires_at,
                                "camera_id": row.camera_id,
                            })
                    except Exception:
                        continue

                with self._cache_lock:
                    self.person_meta = meta
                    self.face_vectors = face_vecs
                    self.centroid_vectors = centroids
                    self.appearance_cache = app_cache
                logger.info(
                    f"FaceRecognitionService reloaded: {len(meta)} persons, {len(face_vecs)} face samples, "
                    f"{sum(len(v) for v in app_cache.values())} active body cache entries."
                )
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"FaceRecognitionService reload skipped/note: {e}")

    def _detect_best_face_in_image(self, bgr_img: np.ndarray, min_score: float = 0.58) -> Optional[Tuple[np.ndarray, float, np.ndarray]]:
        """Trả về `(raw_face_row, score, tight_face_crop)` cho khuôn mặt rõ/lớn nhất trong ảnh."""
        if bgr_img is None or bgr_img.size == 0 or not self.ensure_models():
            return None
        h, w = bgr_img.shape[:2]
        if h < 24 or w < 24:
            return None

        with self._model_lock:
            self.detector.setInputSize((w, h))
            self.detector.setScoreThreshold(float(min_score))
            _, faces = self.detector.detect(bgr_img)

        if faces is None or len(faces) == 0:
            return None

        best_row = None
        best_rank = -1.0
        for row in faces:
            bw, bh = float(row[2]), float(row[3])
            score = float(row[14])
            if bw < 20 or bh < 20 or score < min_score:
                continue
            rank = score * float(np.sqrt(max(1.0, bw * bh)))
            if rank > best_rank:
                best_rank = rank
                best_row = row

        if best_row is None:
            return None

        fx, fy, fw, fh = int(best_row[0]), int(best_row[1]), int(best_row[2]), int(best_row[3])
        pad_x = int(fw * 0.25)
        pad_y = int(fh * 0.25)
        cx1 = max(0, fx - pad_x)
        cy1 = max(0, fy - pad_y)
        cx2 = min(w, fx + fw + pad_x)
        cy2 = min(h, fy + fh + pad_y)
        face_crop = bgr_img[cy1:cy2, cx1:cx2].copy()
        return best_row, float(best_row[14]), face_crop

    def score_face_quality(self, person_crop: Optional[np.ndarray]) -> Tuple[float, Optional[np.ndarray]]:
        """
        Chấm nhanh chất lượng khuôn mặt trên vùng đầu-vai để Tracker giữ lại các frame nhìn rõ mặt nhất.
        Trả về `(quality_score, head_crop)`.
        """
        if person_crop is None or person_crop.size == 0 or not self.ensure_models():
            return 0.0, None
        head = _crop_head_shoulder(person_crop)
        res = self._detect_best_face_in_image(head, min_score=0.58)
        if res is None:
            return 0.0, head
        row, score, _ = res
        area = float(max(1.0, row[2] * row[3]))
        return float(score * np.sqrt(area)), head

    def extract_face_and_embedding(
        self,
        bgr_img: Optional[np.ndarray],
        sensitive: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """
        Dò khuôn mặt (thử ảnh đầu-vai/gốc, CLAHE, và upscale nếu chế độ sensitive),
        căn chỉnh theo 5 điểm mốc và trích xuất vector SFace 128 chiều.
        """
        if bgr_img is None or bgr_img.size == 0 or not self.ensure_models():
            return None

        candidates: List[np.ndarray] = []
        h, w = bgr_img.shape[:2]
        if h > w * 1.25:
            # Có thể là ảnh toàn thân người -> ưu tiên vùng đầu-vai trước
            head = _crop_head_shoulder(bgr_img)
            candidates.append(head)
            candidates.append(_apply_clahe_bgr(head))
        candidates.append(bgr_img)
        if sensitive:
            candidates.append(_apply_clahe_bgr(bgr_img))
            if max(h, w) < 500:
                up = cv2.resize(bgr_img, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC)
                candidates.append(up)
                candidates.append(_apply_clahe_bgr(up))

        min_score = 0.50 if sensitive else 0.60
        best_found = None
        best_src = None
        best_quality = -1.0

        for cand in candidates:
            res = self._detect_best_face_in_image(cand, min_score=min_score)
            if res is None:
                continue
            row, score, face_crop = res
            q = score * float(np.sqrt(max(1.0, row[2] * row[3])))
            if q > best_quality:
                best_quality = q
                best_found = (row, score, face_crop)
                best_src = cand
            # Nếu đã bắt được mặt rõ nét trên candidate đầu tiên thì dừng sớm tiết kiệm CPU
            if not sensitive and score >= 0.82 and row[2] >= 36:
                break

        if best_found is None or best_src is None:
            return None

        row, score, face_crop = best_found
        try:
            with self._model_lock:
                aligned = self.recognizer.alignCrop(best_src, row)
                feat = self.recognizer.feature(aligned)
            emb = _l2_normalize(feat)
            return {
                "embedding": emb,
                "face_score": float(score),
                "face_crop": face_crop if face_crop.size > 0 else aligned,
                "aligned_face": aligned,
            }
        except Exception as e:
            logger.debug(f"SFace feature extraction failed: {e}")
            return None

    def match_face_embeddings(self, embeddings: List[np.ndarray]) -> Tuple[Optional[int], float]:
        """So khớp nhiều vector mặt (multi-frame + average centroid) với kho mẫu trong RAM."""
        if not embeddings:
            return None, 0.0

        probe_vecs = [_l2_normalize(e) for e in embeddings]
        if len(probe_vecs) > 1:
            probe_vecs.append(_l2_normalize(np.mean(probe_vecs, axis=0)))

        with self._cache_lock:
            gallery = list(self.face_vectors) + list(self.centroid_vectors)

        if not gallery:
            return None, 0.0

        best_pid: Optional[int] = None
        best_sim = -1.0
        for pvec in probe_vecs:
            for pid, gvec in gallery:
                sim = float(np.dot(pvec, gvec))
                if sim > best_sim:
                    best_sim = sim
                    best_pid = pid

        if best_pid is not None and best_sim >= FACE_MATCH_THRESHOLD:
            return best_pid, best_sim
        return None, max(0.0, best_sim)

    def match_body_appearance(self, person_crop: Optional[np.ndarray]) -> Tuple[Optional[int], float]:
        """
        Đối chiếu trang phục trong ca (12h) khi quay lưng/mờ mặt.
        Chỉ trả về `person_id` khi đạt >= BODY_REID_THRESHOLD và tách biệt với người khác >= BODY_REID_MARGIN.
        """
        probe = extract_body_appearance(person_crop)
        if probe is None:
            return None, 0.0

        now = datetime.now()
        best_scores_by_person: Dict[int, float] = {}
        with self._cache_lock:
            for pid, entries in self.appearance_cache.items():
                max_s = -1.0
                for item in entries:
                    if item["expires_at"] <= now:
                        continue
                    s = float(np.dot(probe, item["embedding"]))
                    if s > max_s:
                        max_s = s
                if max_s > 0.0:
                    best_scores_by_person[pid] = max_s

        if not best_scores_by_person:
            return None, 0.0

        ranked = sorted(best_scores_by_person.items(), key=lambda x: x[1], reverse=True)
        top_pid, top_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else None

        if top_score < BODY_REID_THRESHOLD:
            return None, top_score
        if second_score is not None and (top_score - second_score) < BODY_REID_MARGIN:
            logger.debug(
                f"Body Re-ID ambiguous (uniform guard): top={top_score:.3f}, second={second_score:.3f}"
            )
            return None, top_score
        return top_pid, top_score

    def learn_body_appearance(
        self,
        person_id: int,
        person_crop: Optional[np.ndarray],
        camera_id: Optional[int] = None,
        sample_image_path: Optional[str] = None,
        force: bool = False,
    ) -> bool:
        """Ghi nhớ đặc trưng trang phục của người đã nhận diện để dùng khi quay lưng trong ca (12h)."""
        vec = extract_body_appearance(person_crop)
        if vec is None:
            return False

        now = datetime.now()
        if not force:
            last_at = self._last_auto_cache_at.get(person_id)
            if last_at and (now - last_at).total_seconds() < 600:
                return False
        self._last_auto_cache_at[person_id] = now

        expires_at = now + timedelta(hours=BODY_CACHE_TTL_HOURS)
        with self._cache_lock:
            lst = self.appearance_cache.setdefault(person_id, [])
            lst.insert(0, {"embedding": vec, "expires_at": expires_at, "camera_id": camera_id})
            self.appearance_cache[person_id] = lst[:4]

        try:
            db = SessionLocal()
            try:
                # Dọn các bản ghi hết hạn của người này
                db.query(PersonAppearanceCache).filter(
                    PersonAppearanceCache.person_id == person_id,
                    PersonAppearanceCache.expires_at <= now,
                ).delete()
                entry = PersonAppearanceCache(
                    person_id=person_id,
                    camera_id=camera_id,
                    appearance_embedding_json=json.dumps([round(float(x), 6) for x in vec.tolist()]),
                    sample_image_path=sample_image_path,
                    expires_at=expires_at,
                    created_at=now,
                )
                db.add(entry)
                db.commit()
            finally:
                db.close()
            return True
        except Exception as e:
            logger.debug(f"Error persisting body appearance cache: {e}")
            return False

    def identify_person_from_event(
        self,
        person_crop: Optional[np.ndarray],
        face_candidates: Optional[List[np.ndarray]] = None,
        camera_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Quy trình nhận dạng đa tầng cho 1 sự kiện người:
        1) Thử dò & so khớp mặt từ danh sách candidate tốt nhất (Multi-frame Voting).
        2) Nếu khớp mặt -> trả về `FACE` + tự học trang phục trong ca.
        3) Nếu không khớp mặt / không thấy mặt -> thử `Body Re-ID` trong ca (chống nhầm đồng phục).
        4) Nếu vẫn không rõ:
           - Có mặt rõ -> `UNKNOWN_FACE` ("Người lạ")
           - Quay lưng / mờ mặt -> `NO_FACE` (None - không đoán mò)
        """
        cands = list(face_candidates or [])
        if person_crop is not None and person_crop.size > 0:
            cands.append(person_crop)

        extracted_embs: List[np.ndarray] = []
        best_face_crop: Optional[np.ndarray] = None
        best_face_score: float = 0.0

        for cand in cands[:4]:
            info = self.extract_face_and_embedding(cand, sensitive=False)
            if info:
                extracted_embs.append(info["embedding"])
                if info["face_score"] > best_face_score:
                    best_face_score = info["face_score"]
                    best_face_crop = info["face_crop"]

        if extracted_embs:
            pid, sim = self.match_face_embeddings(extracted_embs)
            if pid is not None:
                with self._cache_lock:
                    p_meta = dict(self.person_meta.get(pid) or {})
                if p_meta:
                    if sim >= 0.40:
                        self.learn_body_appearance(pid, person_crop, camera_id=camera_id, force=False)
                    return {
                        "matched": True,
                        "method": "FACE",
                        "known_person_id": pid,
                        "person_name": p_meta["full_name"],
                        "person_code": p_meta.get("person_code"),
                        "group_type": p_meta.get("group_type", "STAFF"),
                        "custom_voice_text": p_meta.get("custom_voice_text"),
                        "score": float(sim),
                        "face_crop": best_face_crop,
                    }

        # Tầng 2: Thử đối chiếu trang phục trong ca (quay lưng hoặc mặt nhòe góc cao)
        reid_pid, reid_score = self.match_body_appearance(person_crop)
        if reid_pid is not None:
            with self._cache_lock:
                p_meta = dict(self.person_meta.get(reid_pid) or {})
            if p_meta:
                return {
                    "matched": True,
                    "method": "BODY_REID",
                    "known_person_id": reid_pid,
                    "person_name": p_meta["full_name"],
                    "person_code": p_meta.get("person_code"),
                    "group_type": p_meta.get("group_type", "STAFF"),
                    "custom_voice_text": p_meta.get("custom_voice_text"),
                    "score": float(reid_score),
                    "face_crop": best_face_crop,
                }

        # Không nhận ra người trong danh bạ
        if extracted_embs and best_face_score >= UNKNOWN_FACE_MIN_SCORE:
            return {
                "matched": False,
                "method": "UNKNOWN_FACE",
                "known_person_id": None,
                "person_name": "Người lạ",
                "person_code": None,
                "score": float(best_face_score),
                "face_crop": best_face_crop,
            }

        return {
            "matched": False,
            "method": "NO_FACE",
            "known_person_id": None,
            "person_name": None,
            "person_code": None,
            "score": None,
            "face_crop": best_face_crop,
        }


face_recognition_service = FaceRecognitionService()
