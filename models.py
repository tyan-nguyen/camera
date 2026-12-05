from datetime import datetime
from sqlalchemy import Column, Integer, BigInteger, String, Boolean, Float, DateTime, ForeignKey, Text, Table, Enum as SQLEnum
from sqlalchemy.orm import relationship
import enum
from database import Base

class VehicleViewEnum(str, enum.Enum):
    FRONT = "front"
    REAR = "rear"
    UNKNOWN = "unknown"

class VehicleTypeEnum(str, enum.Enum):
    CAR = "car"                   # Xe ô tô (gồm ô tô con, xe tải, xe buýt, xe khách, container...)
    MOTORCYCLE = "motorcycle"     # Xe máy, mô tô 2 bánh
    UNKNOWN = "unknown"

class CameraFunctionEnum(str, enum.Enum):
    ANPR = "ANPR"                           # Camera đọc biển số (thực hiện nhận dạng vào - ra)
    PERSON_DETECTION = "PERSON_DETECTION"   # Camera chuyên nhận diện người xuất hiện / ra vào cửa
    PERSON_PRESENCE = "PERSON_PRESENCE"     # Camera chỉ phát hiện có người xuất hiện (không xét đi vào / đi ra)
    ANPR_AND_PERSON = "ANPR_AND_PERSON"     # Camera kết hợp đọc biển số xe & nhận diện người (lưu 2 bảng riêng)
    SURVEILLANCE = "SURVEILLANCE"           # Camera quan sát (chỉ xem trực tiếp, không nhận dạng)

class PersonDirectionEnum(str, enum.Enum):
    IN = "IN"             # Người đi vào cửa / vùng ROI
    OUT = "OUT"           # Người đi ra cửa / vùng ROI
    APPEAR = "APPEAR"     # Người xuất hiện / đứng trong vùng giám sát

class TrafficDirectionEnum(str, enum.Enum):
    TWO_WAY = "TWO_WAY"                  # Cổng 1 Camera: Hai chiều tự động (Trước = Đi ra, Sau = Về bãi)
    OUT_FRONT_ONLY = "OUT_FRONT_ONLY"    # Cổng 1 Làn Chung / Cổng Ra: Chiều RA chỉ bắt mặt trước (Bỏ qua đuôi xe vào)
    IN_FRONT_ONLY = "IN_FRONT_ONLY"      # Cổng 1 Làn Chung / Cổng Vào: Chiều VÀO chỉ bắt mặt trước (Bỏ qua đuôi xe ra)
    OUT_ALL = "OUT_ALL"                  # Cổng 2 Làn Riêng: Làn RA riêng biệt (Mọi góc chụp đều là xe ra)
    IN_ALL = "IN_ALL"                    # Cổng 2 Làn Riêng: Làn VÀO riêng biệt (Mọi góc chụp đều là xe vào)

DEFAULT_ZONE_LABELS = {
    "TRUONGLAI": "Trường Lái",
    "KHO_BAI": "Kho Bãi",
    "GS_PHONGTHI": "Giám sát phòng thi",
    "TRU_SO": "Trụ Sở",
    "KHO_XE": "Bãi Xe",
}

# Bảng liên kết nhiều - nhiều: Phân quyền Camera cho từng Tài khoản người dùng
user_camera_permissions = Table(
    "user_camera_permissions",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("camera_id", Integer, ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True),
    mysql_charset='utf8mb4',
    mysql_collate='utf8mb4_unicode_ci'
)

# Bảng liên kết nhiều - nhiều: Gán nhiều Loại Sự Kiện Giám Sát Người cho từng Camera
camera_person_event_types = Table(
    "camera_person_event_types",
    Base.metadata,
    Column("camera_id", Integer, ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True),
    Column("event_type_id", Integer, ForeignKey("person_monitoring_event_types.id", ondelete="CASCADE"), primary_key=True),
    mysql_charset='utf8mb4',
    mysql_collate='utf8mb4_unicode_ci'
)


class PersonMonitoringEventType(Base):
    """Loại sự kiện giám sát nhận diện người (VD: Thi sát hạch, Trực đêm kho, Giờ hành chính...)"""
    __tablename__ = "person_monitoring_event_types"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    code = Column(String(50), unique=True, index=True, nullable=False)
    name = Column(String(150), nullable=False)
    description = Column(String(500), nullable=True)
    color = Column(String(20), default="amber", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    events = relationship("PersonMonitoringEvent", back_populates="event_type", cascade="all, delete-orphan")
    cameras = relationship("Camera", secondary=camera_person_event_types, back_populates="person_event_types")


class PersonMonitoringEvent(Base):
    """Bảng danh sách sự kiện giám sát theo khung giờ cụ thể (Từ ngày giờ -> Đến ngày giờ)"""
    __tablename__ = "person_monitoring_events"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    event_type_id = Column(Integer, ForeignKey("person_monitoring_event_types.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    summary = Column(Text, nullable=True)
    start_time = Column(DateTime, nullable=False, index=True)
    end_time = Column(DateTime, nullable=False, index=True)
    note = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_by = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    event_type = relationship("PersonMonitoringEventType", back_populates="events")

class ActionGroup(Base):
    """Nhóm camera theo hành động: kiểm tra đăng ký lịch, kiểm tra thuê xe, kiểm tra lấy đơn..."""
    __tablename__ = "action_groups"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(255), nullable=False)                         # e.g. "Kiểm tra đăng ký lịch"
    code = Column(String(100), unique=True, index=True, nullable=False) # e.g. "KIEM_TRA_DANG_KY_LICH"
    api_url = Column(String(500), nullable=False)                      # URL Webhook API để gọi sau khi nhận dạng
    http_method = Column(String(10), default="POST")                   # GET / POST
    headers_json = Column(String(1000), nullable=True, default=None)   # Custom HTTP headers (JSON string)
    auth_token = Column(String(500), nullable=True, default=None)       # API Token / Bearer Token
    auth_type = Column(String(50), default="BEARER", nullable=False)    # BEARER, API_KEY, NONE
    description = Column(String(255), nullable=True, default=None)
    apply_car = Column(Boolean, default=True)                          # Áp dụng Webhook cho toàn bộ nhóm Xe Ô Tô (ô tô, tải, buýt)
    apply_motorcycle = Column(Boolean, default=True)                   # Áp dụng Webhook cho Xe Máy
    push_condition = Column(String(50), default="DEFAULT", nullable=False) # DEFAULT (Luôn gửi), WHEN_TRUE (Chỉ khi true), WHEN_FALSE (Chỉ khi false), NEVER (Tắt thông báo)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    cameras = relationship("Camera", foreign_keys="[Camera.action_group_id]", back_populates="action_group")

class Camera(Base):
    __tablename__ = "cameras"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    camera_name = Column(String(255), nullable=False)
    camera_code = Column(String(100), nullable=True, index=True)  # Mã định danh camera đồng bộ API đối tác (e.g. cong_cantin, cong_san_cam_bien)
    rtsp_url = Column(String(500), nullable=False)
    target_fps = Column(Integer, default=6)
    is_active = Column(Boolean, default=True)
    is_recording = Column(Boolean, default=False)  # Bật/Tắt lưu video riêng cho camera này
    display_order = Column(Integer, default=0, nullable=False, index=True)  # Số thứ tự hiển thị trên Live Dashboard
    
    # 1. Nhóm theo vùng (TRUONGLAI, KHO_BAI, GS_PHONGTHI, TRU_SO...)
    zone_code = Column(String(50), default="TRUONGLAI", index=True)
    zone_name = Column(String(100), default="Trường Lái")
    
    # 2. Nhóm theo chức năng (ANPR: đọc biển số, SURVEILLANCE: quan sát)
    camera_function = Column(String(50), default=CameraFunctionEnum.ANPR.value)
    
    # 3. Nhóm theo hành động (Liên kết tới bảng action_groups)
    action_group_id = Column(Integer, ForeignKey("action_groups.id", ondelete="SET NULL"), nullable=True)
    action_group_front_id = Column(Integer, ForeignKey("action_groups.id", ondelete="SET NULL"), nullable=True)
    action_group_rear_id = Column(Integer, ForeignKey("action_groups.id", ondelete="SET NULL"), nullable=True)

    # 4. Hướng luồng giao thông của Camera (TWO_WAY, OUT_FRONT_ONLY, IN_FRONT_ONLY, OUT_ALL, IN_ALL)
    traffic_direction = Column(String(50), default=TrafficDirectionEnum.TWO_WAY.value, nullable=False)

    detection_zone = Column(String(2000), nullable=True, default=None)  # JSON lưu danh sách các điểm polygon vùng khoanh ROI
    webhook_events = Column(String(100), default="CREATE,UPDATE")        # Danh sách sự kiện gửi webhook (CREATE,UPDATE,DELETE,RESTORE)

    # 5. Cấu hình Nhận diện người xuất hiện & hướng đi qua cửa (ROI)
    person_cooldown_seconds = Column(Integer, default=15, nullable=False)        # Thời gian nghỉ chống báo lặp liên tiếp (giây)
    person_alert_enabled = Column(Boolean, default=True, nullable=False)         # Bật/Tắt âm thanh cảnh báo & Push FCM cho người
    person_in_direction = Column(String(30), default="TOP_TO_BOTTOM", nullable=False) # TOP_TO_BOTTOM, BOTTOM_TO_TOP, LEFT_TO_RIGHT, RIGHT_TO_LEFT, ROI_ENTER_EXIT
    person_direction_filter = Column(String(20), default="BOTH", nullable=False) # BOTH, IN_ONLY, OUT_ONLY
    person_identify_enabled = Column(Boolean, default=False, nullable=False)     # Bật/Tắt nhận dạng danh tính & đọc tên người

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    action_group = relationship("ActionGroup", foreign_keys=[action_group_id], back_populates="cameras")
    action_group_front = relationship("ActionGroup", foreign_keys=[action_group_front_id])
    action_group_rear = relationship("ActionGroup", foreign_keys=[action_group_rear_id])
    logs = relationship("VehicleLog", back_populates="camera", cascade="all, delete-orphan")
    person_logs = relationship("PersonLog", back_populates="camera", cascade="all, delete-orphan")
    users = relationship("User", secondary=user_camera_permissions, back_populates="allowed_cameras")
    person_event_types = relationship("PersonMonitoringEventType", secondary=camera_person_event_types, back_populates="cameras")
    recordings = relationship("VideoRecording", back_populates="camera", cascade="all, delete-orphan")
    export_jobs = relationship("VideoExportJob", back_populates="camera", cascade="all, delete-orphan")

class VideoRecording(Base):
    """Lưu trữ metadata của các đoạn video phân đoạn (Continuous / Segmented Video Recording)"""
    __tablename__ = "video_recordings"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(BigInteger, primary_key=True, index=True, autoincrement=True)
    camera_id = Column(Integer, ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    start_time = Column(DateTime, nullable=False, index=True)
    end_time = Column(DateTime, nullable=True, index=True)
    file_path = Column(String(500), nullable=False)                    # Đường dẫn file MP4 tương đối hoặc tuyệt đối
    file_size_mb = Column(Float, default=0.0)                          # Dung lượng MB
    duration_seconds = Column(Integer, default=0)                      # Thời lượng thực tế tính theo giây
    status = Column(String(30), default="completed", index=True)       # recording, completed, error
    created_at = Column(DateTime, default=datetime.utcnow)

    camera = relationship("Camera", back_populates="recordings")

class VideoExportJob(Base):
    """Lưu trữ lịch sử các đoạn video clip được trích xuất (Cắt video MP4 theo yêu cầu)"""
    __tablename__ = "video_export_jobs"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(BigInteger, primary_key=True, index=True, autoincrement=True)
    camera_id = Column(Integer, ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=True)                         # Tiêu đề hoặc ghi chú đoạn video trích xuất
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    output_file_path = Column(String(500), nullable=False)             # File MP4 kết quả
    file_size_mb = Column(Float, default=0.0)
    duration_seconds = Column(Integer, default=0)
    status = Column(String(30), default="completed", index=True)       # pending, processing, completed, failed
    error_message = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    camera = relationship("Camera", back_populates="export_jobs")

class VehicleLog(Base):
    __tablename__ = "vehicle_logs"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(BigInteger, primary_key=True, index=True, autoincrement=True)
    camera_id = Column(Integer, ForeignKey("cameras.id"), nullable=False)
    plate_number = Column(String(50), index=True, nullable=False)
    vehicle_view = Column(String(20), default=VehicleViewEnum.UNKNOWN.value, index=True)
    vehicle_type = Column(String(20), default=VehicleTypeEnum.CAR.value, index=True) # car, motorcycle, unknown
    confidence_score = Column(Float, default=0.0)
    image_full_path = Column(String(500), nullable=False)
    image_plate_path = Column(String(500), nullable=False)
    video_path = Column(String(500), nullable=True)                    # Đường dẫn video clip ngắn (-5s đến +5s)
    
    # Thông tin phân loại & hành động tại thời điểm ghi nhận
    zone_code = Column(String(50), nullable=True, index=True)
    action_group_id = Column(Integer, nullable=True)
    action_group_name = Column(String(255), nullable=True)
    action_status = Column(String(50), nullable=True, index=True)      # APPROVED, UNPLANNED, REJECTED, WARNING, INFO
    vehicle_classification = Column(String(50), nullable=True, index=True) # INTERNAL_VALID, INTERNAL_UNPLANNED, EXTERNAL_UNKNOWN...
    action_result_raw = Column(Text, nullable=True)                    # JSON chi tiết phản hồi từ Webhook API
    alert_level = Column(String(20), default="normal")                 # normal, warning, danger
    
    summary = Column(String(250), nullable=True, default=None)
    detected_at = Column(DateTime, default=datetime.utcnow, index=True)

    # Thông tin chỉnh sửa thủ công
    is_edited = Column(Boolean, default=False, index=True)
    original_plate_number = Column(String(50), nullable=True)
    original_vehicle_view = Column(String(20), nullable=True)
    original_image_full_path = Column(String(500), nullable=True)
    original_image_plate_path = Column(String(500), nullable=True)
    updated_by = Column(String(100), nullable=True)
    updated_at = Column(DateTime, nullable=True)

    # Quản lý Xóa mềm & Thùng rác
    is_deleted = Column(Boolean, default=False, index=True)
    deleted_at = Column(DateTime, nullable=True, index=True)
    deleted_by = Column(String(100), nullable=True)

    # Quản lý Trạng thái Đồng bộ Webhook (Transactional Outbox)
    sync_status = Column(String(30), default="SYNCED", index=True)     # SYNCED, PENDING_SYNC, SYNC_FAILED, NOT_APPLICABLE
    last_sync_at = Column(DateTime, nullable=True)
    sync_error = Column(Text, nullable=True)

    camera = relationship("Camera", back_populates="logs")


class PersonLog(Base):
    """Bảng lưu trữ độc lập lịch sử sự kiện phát hiện người xuất hiện / đi vào - đi ra cửa"""
    __tablename__ = "person_logs"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(BigInteger, primary_key=True, index=True, autoincrement=True)
    camera_id = Column(Integer, ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    person_count = Column(Integer, default=1, nullable=False)
    direction = Column(String(20), default=PersonDirectionEnum.APPEAR.value, index=True)  # IN, OUT, APPEAR
    confidence_score = Column(Float, default=0.0)
    image_full_path = Column(String(500), nullable=False)
    image_crop_path = Column(String(500), nullable=False)
    video_path = Column(String(500), nullable=True)

    zone_code = Column(String(50), nullable=True, index=True)
    alert_level = Column(String(20), default="warning")
    summary = Column(String(250), nullable=True)
    monitoring_event_id = Column(Integer, nullable=True, index=True)
    monitoring_event_title = Column(String(255), nullable=True)
    known_person_id = Column(Integer, nullable=True, index=True)
    person_name = Column(String(150), nullable=True, index=True)
    person_code = Column(String(50), nullable=True)
    identity_score = Column(Float, nullable=True)
    identify_method = Column(String(20), nullable=True)  # FACE, BODY_REID, UNKNOWN_FACE, NO_FACE, MANUAL
    image_face_path = Column(String(500), nullable=True)
    detected_at = Column(DateTime, default=datetime.now, index=True)

    # Quản lý Xóa mềm & Thùng rác riêng cho sự kiện người
    is_deleted = Column(Boolean, default=False, index=True)
    deleted_at = Column(DateTime, nullable=True, index=True)
    deleted_by = Column(String(100), nullable=True)

    camera = relationship("Camera", back_populates="person_logs")

class DeviceToken(Base):
    """Quản lý FCM Token thiết bị Android / iOS để nhận thông báo đẩy"""
    __tablename__ = "device_tokens"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(BigInteger, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    fcm_token = Column(String(255), nullable=False, index=True)
    device_name = Column(String(255), nullable=True)                   # e.g. "Samsung Galaxy S23", "Xiaomi Redmi Note"
    platform = Column(String(20), default="android")                  # android, ios, web
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="device_tokens")

class SystemSettings(Base):
    __tablename__ = "system_settings"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, default=1)
    ocr_engine_type = Column(String(50), default="yolo_local")  # yolo_local, lmstudio_api, openai_api, gemini_api
    
    # Cấu hình LM Studio Model Local (VLM)
    lmstudio_base_url = Column(String(500), default="http://localhost:1234/v1")
    lmstudio_model_name = Column(String(100), default="default")
    lmstudio_api_key = Column(String(500), default="", nullable=True)

    # Cấu hình OpenAI Vision API
    openai_api_key = Column(String(500), default="")
    openai_model_name = Column(String(100), default="gpt-4o-mini")
    
    # Cấu hình Gemini Vision API
    gemini_api_key = Column(String(500), default="")
    gemini_model_name = Column(String(100), default="gemini-2.0-flash")
    
    # Cấu hình Firebase Cloud Messaging (FCM Push Notification)
    fcm_server_key = Column(String(500), default="", nullable=True)
    fcm_project_id = Column(String(100), default="", nullable=True)

    # Cấu hình Lưu trữ Video & Playback
    video_storage_path = Column(String(500), default="storage/recordings", nullable=True)
    video_segment_minutes = Column(Integer, default=5, nullable=True)      # Thời lượng phân đoạn video (5, 10, 15 phút)
    video_retention_days = Column(Integer, default=15, nullable=True)      # Tự động dọn dẹp sau N ngày
    auto_cleanup_disk = Column(Boolean, default=True, nullable=True)       # Tự động dọn dẹp khi ổ đĩa đầy
    enable_event_video_clip = Column(Boolean, default=True, nullable=True) # Lưu kèm video clip ngắn (-5s đến +5s)
    event_video_pre_seconds = Column(Integer, default=5, nullable=True)    # Số giây trước sự kiện
    event_video_post_seconds = Column(Integer, default=5, nullable=True)   # Số giây sau sự kiện

    # Cấu hình Tích hợp API Tra cứu Biển số theo Mã xe sát hạch
    vehicle_lookup_api_url = Column(String(500), default="http://localhost:9999/api2/take-plate-by-number", nullable=True)
    vehicle_lookup_api_token = Column(String(255), default="truonglai_camera_secure_token_2026", nullable=True)

    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class UserRoleEnum(str, enum.Enum):
    ADMIN = "admin"        # Toàn quyền cấu hình, camera, tài khoản, sửa/xóa log
    QUAN_LY = "quan_ly"    # Xem camera được phân quyền, xem sự kiện, sửa biển số, xóa sự kiện
    USER = "user"          # Chỉ xem camera và xem sự kiện được phân quyền
    QUAN_SAT = "quan_sat"  # Người quan sát: CHỈ XEM video Live & Xem lại camera được phân công

class User(Base):
    __tablename__ = "users"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    username = Column(String(100), unique=True, index=True, nullable=False)
    full_name = Column(String(255), nullable=True)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(50), default=UserRoleEnum.USER.value, nullable=False)  # admin, quan_ly, user
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    allowed_cameras = relationship("Camera", secondary=user_camera_permissions, back_populates="users")
    device_tokens = relationship("DeviceToken", back_populates="user", cascade="all, delete-orphan")

class WebhookSyncQueue(Base):
    """
    Bảng lưu trữ hàng đợi đồng bộ Webhook (Transactional Outbox Queue)
    Đảm bảo 100% không mất dữ liệu khi API đối tác bị mất kết nối, sập server hoặc chập chờn.
    Hỗ trợ phát lại tự động (Auto-Replay) theo FIFO và thử lại theo cơ chế Exponential Backoff.
    """
    __tablename__ = "webhook_sync_queue"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(BigInteger, primary_key=True, index=True, autoincrement=True)
    action_group_id = Column(Integer, ForeignKey("action_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    log_id = Column(BigInteger, ForeignKey("vehicle_logs.id", ondelete="CASCADE"), nullable=True, index=True)
    camera_id = Column(Integer, ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True, index=True)
    
    event_action = Column(String(20), nullable=False, index=True)       # CREATE, UPDATE, DELETE, RESTORE
    event_id = Column(String(100), nullable=False, index=True)          # EVT_... định danh duy nhất chống lặp
    plate_number = Column(String(50), nullable=True, index=True)
    payload_json = Column(Text, nullable=False)                          # Chuỗi JSON body chuẩn bị gửi
    
    status = Column(String(30), default="PENDING", index=True)           # PENDING, SYNCING, SUCCESS, FAILED, CANCELLED
    retry_count = Column(Integer, default=0)
    max_retries = Column(Integer, default=10)
    next_retry_at = Column(DateTime, default=datetime.utcnow, index=True)
    last_error = Column(Text, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    synced_at = Column(DateTime, nullable=True)

    action_group = relationship("ActionGroup")
    log = relationship("VehicleLog")
    camera = relationship("Camera")


class SearchShortcut(Base):
    """Lối tắt tìm kiếm động trong Tra cứu lịch sử (Search Shortcuts / Presets)"""
    __tablename__ = "search_shortcuts"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(100), nullable=False)                                # Tên hiển thị lối tắt
    camera_id = Column(Integer, ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True, index=True) # Camera lọc
    zone_code = Column(String(50), nullable=True)                             # Vùng: TRUONGLAI, KHO_BAI, GS_PHONGTHI...
    vehicle_type = Column(String(50), nullable=True)                          # car, motorcycle
    vehicle_view = Column(String(50), nullable=True)                          # front, rear, unknown
    vehicle_classification = Column(String(50), nullable=True)                # INTERNAL_VALID, INTERNAL_UNPLANNED, EXTERNAL_UNKNOWN
    action_status = Column(String(50), nullable=True)                         # APPROVED, UNPLANNED, REJECTED, WARNING, INFO
    plate_number = Column(String(50), nullable=True)                          # Biển số định sẵn
    color = Column(String(50), default="blue")                                # Tông màu nút: blue, emerald, amber, rose, indigo, purple, cyan
    icon = Column(String(50), default="fa-filter")                            # FontAwesome icon
    order_index = Column(Integer, default=0)                                 # Thứ tự sắp xếp
    is_active = Column(Boolean, default=True)                                 # Bật/Tắt hiển thị
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    camera = relationship("Camera")


class KnownPerson(Base):
    """Danh bạ nhân sự / người quen để nhận diện danh tính & đọc tên"""
    __tablename__ = "known_persons"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    person_code = Column(String(50), unique=True, nullable=True, index=True)
    full_name = Column(String(150), nullable=False, index=True)
    department = Column(String(150), nullable=True)
    group_type = Column(String(30), default="STAFF", nullable=False)  # STAFF, VIP, WARNING
    custom_voice_text = Column(String(255), nullable=True)
    avatar_path = Column(String(500), nullable=True)
    note = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    faces = relationship("KnownPersonFace", back_populates="person", cascade="all, delete-orphan")
    appearance_caches = relationship("PersonAppearanceCache", back_populates="person", cascade="all, delete-orphan")


class KnownPersonFace(Base):
    """Các mẫu khuôn mặt đã đăng ký hoặc train bổ sung từ ảnh camera thực tế"""
    __tablename__ = "known_person_faces"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    person_id = Column(Integer, ForeignKey("known_persons.id", ondelete="CASCADE"), nullable=False, index=True)
    image_path = Column(String(500), nullable=False)
    embedding_json = Column(Text, nullable=False)
    face_score = Column(Float, default=0.0, nullable=False)
    source = Column(String(30), default="upload", nullable=False)  # upload, trained_from_log
    source_log_id = Column(BigInteger, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    person = relationship("KnownPerson", back_populates="faces")


class PersonAppearanceCache(Base):
    """Bộ nhớ trang phục ngắn hạn trong ca (12h) hỗ trợ nhận diện khi quay lưng / khuất mặt"""
    __tablename__ = "person_appearance_cache"
    __table_args__ = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_unicode_ci'}

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    person_id = Column(Integer, ForeignKey("known_persons.id", ondelete="CASCADE"), nullable=False, index=True)
    camera_id = Column(Integer, nullable=True)
    appearance_embedding_json = Column(Text, nullable=False)
    sample_image_path = Column(String(500), nullable=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.now)

    person = relationship("KnownPerson", back_populates="appearance_caches")


