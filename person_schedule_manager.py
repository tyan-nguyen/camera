import logging
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from database import SessionLocal
from models import PersonMonitoringEvent, PersonMonitoringEventType

logger = logging.getLogger(__name__)


class PersonScheduleManager:
    """
    Quản lý bộ nhớ đệm (in-memory cache) cho Loại Sự Kiện & Danh Sách Sự Kiện Giám Sát Người.
    - Nếu Camera KHÔNG gán loại sự kiện nào (`event_type_ids` rỗng): nhận diện toàn thời gian (24/7).
    - Nếu Camera CÓ gán >= 1 loại sự kiện: chỉ kích hoạt nhận diện khi thời điểm hiện tại nằm trong
      khung `start_time <= now <= end_time` của ít nhất 1 sự kiện đang bật thuộc các loại đã gán;
      ngược lại tạm dừng quét (chỉ hiển thị live).
    """

    _instance = None
    _lock = threading.RLock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(PersonScheduleManager, cls).__new__(cls)
                cls._instance._init_cache()
            return cls._instance

    def _init_cache(self):
        self.events_by_type: Dict[int, List[Dict[str, Any]]] = {}
        self.last_loaded_at: float = 0.0
        self.refresh_interval_seconds: int = 60
        self.reload_from_db()

    def reload_from_db(self) -> None:
        """Nạp lại toàn bộ sự kiện đang bật từ MySQL vào RAM."""
        try:
            db = SessionLocal()
            try:
                rows = (
                    db.query(PersonMonitoringEvent, PersonMonitoringEventType)
                    .join(
                        PersonMonitoringEventType,
                        PersonMonitoringEvent.event_type_id == PersonMonitoringEventType.id,
                    )
                    .filter(
                        PersonMonitoringEvent.is_active == True,
                        PersonMonitoringEventType.is_active == True,
                    )
                    .order_by(PersonMonitoringEvent.start_time.asc(), PersonMonitoringEvent.id.asc())
                    .all()
                )
                grouped: Dict[int, List[Dict[str, Any]]] = {}
                for ev, ev_type in rows:
                    grouped.setdefault(ev.event_type_id, []).append(
                        {
                            "id": ev.id,
                            "event_type_id": ev.event_type_id,
                            "event_type_code": ev_type.code,
                            "event_type_name": ev_type.name,
                            "event_type_color": ev_type.color or "amber",
                            "title": ev.title,
                            "summary": ev.summary,
                            "start_time": ev.start_time,
                            "end_time": ev.end_time,
                        }
                    )
                with self._lock:
                    self.events_by_type = grouped
                    self.last_loaded_at = time.time()
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"PersonScheduleManager reload skipped/note: {e}")

    def get_active_event(
        self,
        event_type_ids: Optional[List[int]],
        now: Optional[datetime] = None,
    ) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """
        Kiểm tra xem tại thời điểm `now` camera có được phép quét nhận diện người không.
        Trả về `(is_allowed, matched_event_dict)`:
        - `(True, None)` nếu camera không gán loại sự kiện nào (chạy 24/7).
        - `(True, event_dict)` nếu có ít nhất 1 sự kiện đang diễn ra trong các loại sự kiện được gán.
        - `(False, None)` nếu đã gán loại sự kiện nhưng không có sự kiện nào đang diễn ra.
        """
        if not event_type_ids:
            return True, None

        if time.time() - self.last_loaded_at > self.refresh_interval_seconds:
            self.reload_from_db()

        check_time = now or datetime.now()
        with self._lock:
            for raw_id in event_type_ids:
                try:
                    et_id = int(raw_id)
                except (TypeError, ValueError):
                    continue
                for ev in self.events_by_type.get(et_id, ()):
                    if ev["start_time"] <= check_time <= ev["end_time"]:
                        return True, dict(ev)

        return False, None


person_schedule_manager = PersonScheduleManager()
