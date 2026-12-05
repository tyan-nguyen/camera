from datetime import datetime
from typing import Optional, List, Any, Dict
from pydantic import BaseModel, ConfigDict

# ==========================================
# 1. Action Group Schemas (Nhóm hành động & Webhook)
# ==========================================
class ActionGroupBase(BaseModel):
    name: str
    code: str
    api_url: str
    http_method: str = "POST"
    headers_json: Optional[str] = None
    auth_token: Optional[str] = None
    auth_type: str = "BEARER"
    description: Optional[str] = None
    apply_car: bool = True
    apply_motorcycle: bool = True
    push_condition: str = "DEFAULT"  # DEFAULT, WHEN_TRUE, WHEN_FALSE, NEVER
    is_active: bool = True

class ActionGroupCreate(ActionGroupBase):
    pass

class ActionGroupUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    api_url: Optional[str] = None
    http_method: Optional[str] = None
    headers_json: Optional[str] = None
    auth_token: Optional[str] = None
    auth_type: Optional[str] = None
    description: Optional[str] = None
    apply_car: Optional[bool] = None
    apply_motorcycle: Optional[bool] = None
    push_condition: Optional[str] = None
    is_active: Optional[bool] = None

class ActionGroupResponse(ActionGroupBase):
    id: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)




# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str


class ActionGroupTestRequest(BaseModel):
    plate_number: str = "51A-12345"
    vehicle_view: str = "front"
    vehicle_type: str = "car"

class ActionGroupTestResponse(BaseModel):
    success: bool
    status_code: int
    raw_response: str
    parsed_result: Optional[Dict[str, Any]] = None
    normalized_status: str = "INFO"
    vehicle_classification: Optional[str] = None
    barrier_action: Optional[str] = "NONE"
    summary: Optional[str] = None
    message: Optional[str] = None
    alert_level: str = "normal"

# ==========================================
# 2. Camera Schemas (Phân loại Vùng, Chức năng, Hành động)
# ==========================================
class CameraBase(BaseModel):
    camera_name: str
    camera_code: Optional[str] = None      # Mã camera đồng bộ Webhook API (e.g. cong_cantin, cong_san_cam_bien)
    rtsp_url: str
    target_fps: int = 6
    is_active: bool = True
    is_recording: bool = False             # Bật/Tắt lưu video cho camera này
    display_order: int = 0                 # Số thứ tự hiển thị trên Live Dashboard
    zone_code: str = "TRUONGLAI"           # TRUONGLAI, KHO_BAI, GS_PHONGTHI, TRU_SO...
    zone_name: str = "Trường Lái"
    camera_function: str = "ANPR"          # ANPR (Đọc biển số), SURVEILLANCE (Quan sát)
    action_group_id: Optional[int] = None
    action_group_front_id: Optional[int] = None
    action_group_rear_id: Optional[int] = None
    traffic_direction: Optional[str] = "TWO_WAY" # TWO_WAY, OUT_FRONT_ONLY, IN_FRONT_ONLY, OUT_ALL, IN_ALL
    detection_zone: Optional[str] = None
    webhook_events: Optional[str] = "CREATE,UPDATE"
    person_cooldown_seconds: int = 15
    person_alert_enabled: bool = True
    person_in_direction: str = "TOP_TO_BOTTOM"
    person_direction_filter: str = "BOTH"
    person_identify_enabled: bool = False
    person_event_type_ids: List[int] = []

class CameraCreate(CameraBase):
    pass

class CameraUpdate(BaseModel):
    camera_name: Optional[str] = None
    camera_code: Optional[str] = None
    rtsp_url: Optional[str] = None
    target_fps: Optional[int] = None
    is_active: Optional[bool] = None
    is_recording: Optional[bool] = None
    display_order: Optional[int] = None
    zone_code: Optional[str] = None
    zone_name: Optional[str] = None
    camera_function: Optional[str] = None
    action_group_id: Optional[int] = None
    action_group_front_id: Optional[int] = None
    action_group_rear_id: Optional[int] = None
    traffic_direction: Optional[str] = None
    detection_zone: Optional[str] = None
    webhook_events: Optional[str] = None
    person_cooldown_seconds: Optional[int] = None
    person_alert_enabled: Optional[bool] = None
    person_in_direction: Optional[str] = None
    person_direction_filter: Optional[str] = None
    person_identify_enabled: Optional[bool] = None
    person_event_type_ids: Optional[List[int]] = None

class CameraResponse(CameraBase):
    id: int
    action_group_name: Optional[str] = None
    action_group_front_name: Optional[str] = None
    action_group_rear_name: Optional[str] = None
    person_event_types: List[Dict[str, Any]] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)




# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str


class CameraReorderItem(BaseModel):
    id: int
    display_order: int

class CameraReorderRequest(BaseModel):
    items: List[CameraReorderItem]


# ==========================================
# 3. Vehicle Log Schemas (Sự kiện nhận diện)
# ==========================================
class VehicleLogBase(BaseModel):
    camera_id: int
    plate_number: str
    vehicle_view: str = "unknown"
    vehicle_type: str = "car"
    confidence_score: float = 0.0
    image_full_path: str
    image_plate_path: str
    video_path: Optional[str] = None
    zone_code: Optional[str] = None
    action_group_id: Optional[int] = None
    action_group_name: Optional[str] = None
    action_status: Optional[str] = None
    vehicle_classification: Optional[str] = None
    action_result_raw: Optional[str] = None
    alert_level: str = "normal"
    summary: Optional[str] = None
    is_edited: bool = False
    original_plate_number: Optional[str] = None
    original_vehicle_view: Optional[str] = None
    original_image_full_path: Optional[str] = None
    original_image_plate_path: Optional[str] = None
    updated_by: Optional[str] = None
    updated_at: Optional[datetime] = None
    is_deleted: bool = False
    deleted_at: Optional[datetime] = None
    deleted_by: Optional[str] = None
    sync_status: Optional[str] = "SYNCED"
    last_sync_at: Optional[datetime] = None
    sync_error: Optional[str] = None

class VehicleLogCreate(VehicleLogBase):
    pass

class VehicleLogResponse(VehicleLogBase):
    id: int
    detected_at: datetime
    camera_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class PaginatedVehicleLogs(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[VehicleLogResponse]

class VehicleLogUpdate(BaseModel):
    plate_number: Optional[str] = None
    vehicle_view: Optional[str] = None
    vehicle_type: Optional[str] = None
    summary: Optional[str] = None
    action_status: Optional[str] = None
    vehicle_classification: Optional[str] = None
    alert_level: Optional[str] = None
    video_path: Optional[str] = None

class BatchDeleteLogsRequest(BaseModel):
    log_ids: List[int]

class CropBoxCoords(BaseModel):
    x: float
    y: float
    width: float
    height: float

class RecaptureImageRequest(BaseModel):
    full_image_base64: str
    crop_box: Optional[CropBoxCoords] = None


# ==========================================
# 3B. Person Detection Log Schemas (Sự kiện phát hiện người)
# ==========================================
class PersonLogBase(BaseModel):
    camera_id: int
    person_count: int = 1
    direction: str = "APPEAR"
    confidence_score: float = 0.0
    image_full_path: str
    image_crop_path: str
    video_path: Optional[str] = None
    zone_code: Optional[str] = None
    alert_level: str = "warning"
    summary: Optional[str] = None
    monitoring_event_id: Optional[int] = None
    monitoring_event_title: Optional[str] = None
    known_person_id: Optional[int] = None
    person_name: Optional[str] = None
    person_code: Optional[str] = None
    identity_score: Optional[float] = None
    identify_method: Optional[str] = None
    image_face_path: Optional[str] = None
    is_deleted: bool = False
    deleted_at: Optional[datetime] = None
    deleted_by: Optional[str] = None

class PersonLogResponse(PersonLogBase):
    id: int
    detected_at: datetime
    camera_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class PaginatedPersonLogs(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[PersonLogResponse]

# ==========================================
# 4. Device Token Schemas (FCM Push Notification)
# ==========================================
class DeviceTokenCreate(BaseModel):
    fcm_token: str
    device_name: Optional[str] = "Android Device"
    platform: str = "android"

class DeviceTokenResponse(BaseModel):
    id: int
    user_id: int
    fcm_token: str
    device_name: Optional[str]
    platform: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)




# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str


class DeviceTestPushRequest(BaseModel):
    title: str = "Thử nghiệm Thông báo ANPR"
    body: str = "Hệ thống kết nối Firebase Cloud Messaging (FCM) thành công!"

# ==========================================
# 5. System Settings Schemas
# ==========================================
class SystemSettingsBase(BaseModel):
    ocr_engine_type: str = "yolo_local"  # yolo_local, lmstudio_api, openai_api, gemini_api
    lmstudio_base_url: Optional[str] = "http://localhost:1234/v1"
    lmstudio_model_name: Optional[str] = "default"
    lmstudio_api_key: Optional[str] = ""
    openai_api_key: Optional[str] = ""
    openai_model_name: Optional[str] = "gpt-4o-mini"
    gemini_api_key: Optional[str] = ""
    gemini_model_name: Optional[str] = "gemini-2.0-flash"
    fcm_server_key: Optional[str] = ""
    fcm_project_id: Optional[str] = ""
    video_storage_path: Optional[str] = "storage/recordings"
    video_segment_minutes: Optional[int] = 5
    video_retention_days: Optional[int] = 15
    auto_cleanup_disk: Optional[bool] = True
    enable_event_video_clip: Optional[bool] = True
    event_video_pre_seconds: Optional[int] = 5
    event_video_post_seconds: Optional[int] = 5
    vehicle_lookup_api_url: Optional[str] = "http://localhost:9999/api2/take-plate-by-number"
    vehicle_lookup_api_token: Optional[str] = "truonglai_camera_secure_token_2026"

class SystemSettingsUpdate(BaseModel):
    ocr_engine_type: Optional[str] = None
    lmstudio_base_url: Optional[str] = None
    lmstudio_model_name: Optional[str] = None
    lmstudio_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    openai_model_name: Optional[str] = None
    gemini_api_key: Optional[str] = None
    gemini_model_name: Optional[str] = None
    fcm_server_key: Optional[str] = None
    fcm_project_id: Optional[str] = None
    video_storage_path: Optional[str] = None
    video_segment_minutes: Optional[int] = None
    video_retention_days: Optional[int] = None
    auto_cleanup_disk: Optional[bool] = None
    enable_event_video_clip: Optional[bool] = None
    event_video_pre_seconds: Optional[int] = None
    event_video_post_seconds: Optional[int] = None
    vehicle_lookup_api_url: Optional[str] = None
    vehicle_lookup_api_token: Optional[str] = None

class SystemSettingsResponse(SystemSettingsBase):
    id: int
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class TestVisionRequest(BaseModel):
    engine_type: str = "lmstudio_api"  # lmstudio_api, openai_api, gemini_api
    base_url: Optional[str] = "http://localhost:1234/v1"
    model_name: Optional[str] = "default"
    api_key: Optional[str] = ""

class TestVehicleLookupRequest(BaseModel):
    api_url: Optional[str] = "http://localhost:9999/api2/take-plate-by-number"
    api_token: Optional[str] = "truonglai_camera_secure_token_2026"
    test_number: Optional[str] = "01"

# ==========================================
# 6. Video Recording & Playback Schemas
# ==========================================
class VideoRecordingResponse(BaseModel):
    id: int
    camera_id: int
    camera_name: Optional[str] = None
    start_time: datetime
    end_time: Optional[datetime] = None
    file_path: str
    file_size_mb: float
    duration_seconds: int
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class TimelineBlock(BaseModel):
    id: int
    start_time: str
    end_time: str
    start_seconds: float     # Số giây tính từ 00:00:00 của ngày được chọn
    end_seconds: float
    duration_seconds: int
    file_size_mb: float

class TimelineEvent(BaseModel):
    id: int
    detected_at: str
    seconds_in_day: float    # Vị trí giây trong ngày
    plate_number: str
    action_status: Optional[str] = None
    alert_level: str = "normal"
    image_full_url: str

class PlaybackTimelineResponse(BaseModel):
    camera_id: int
    camera_name: str
    date: str                # YYYY-MM-DD
    total_recordings: int
    total_events: int
    blocks: List[TimelineBlock]
    events: List[TimelineEvent]

class VideoExportRequest(BaseModel):
    camera_id: int
    start_time: str          # YYYY-MM-DD HH:MM:SS
    end_time: str            # YYYY-MM-DD HH:MM:SS
    title: Optional[str] = None

class VideoExportResponse(BaseModel):
    id: int
    camera_id: int
    title: Optional[str] = None
    start_time: datetime
    end_time: datetime
    output_file_path: str
    download_url: str
    file_size_mb: float
    duration_seconds: int
    status: str
    created_at: datetime
    success: bool = True
    message: Optional[str] = "Cắt và xuất video thành công"

    model_config = ConfigDict(from_attributes=True)

class StorageStatusResponse(BaseModel):
    storage_path: str
    total_gb: float
    used_gb: float
    free_gb: float
    used_percent: float
    recordings_size_gb: float
    recordings_count: int
    retention_days: int
    auto_cleanup_disk: bool
    is_disk_low: bool = False

# ==========================================
# 6. User & Permission Schemas
# ==========================================
class UserLoginRequest(BaseModel):
    username: str
    password: str

class UserCreate(BaseModel):
    username: str
    full_name: Optional[str] = None
    password: str
    role: str = "user"  # admin, quan_ly, user
    is_active: bool = True
    assigned_camera_ids: Optional[List[int]] = []

class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    assigned_camera_ids: Optional[List[int]] = None

class UserChangePassword(BaseModel):
    old_password: str
    new_password: str

class UserResponse(BaseModel):
    id: int
    username: str
    full_name: Optional[str] = None
    role: str
    is_active: bool
    assigned_camera_ids: List[int] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)




# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str


# ==========================================
# 7. Webhook Sync Queue & Health Check Schemas
# ==========================================
class WebhookSyncItemResponse(BaseModel):
    id: int
    action_group_id: int
    action_group_name: Optional[str] = None
    log_id: Optional[int] = None
    camera_id: Optional[int] = None
    camera_name: Optional[str] = None
    event_action: str
    event_id: str
    plate_number: Optional[str] = None
    status: str
    retry_count: int
    max_retries: int
    next_retry_at: datetime
    last_error: Optional[str] = None
    created_at: datetime
    synced_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

class PaginatedWebhookSyncQueue(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[WebhookSyncItemResponse]

class WebhookHealthStatusResponse(BaseModel):
    action_group_id: int
    action_group_name: str
    code: str
    api_url: str
    http_method: str
    is_active: bool
    status: str                         # ONLINE, OFFLINE, DEGRADED
    circuit_state: str                  # CLOSED, OPEN, HALF_OPEN
    circuit_breaker_state: Optional[str] = None
    latency_ms: Optional[float] = None
    last_response_time_ms: Optional[float] = None
    last_checked_at: Optional[datetime] = None
    last_error: Optional[str] = None
    consecutive_failures: int = 0
    pending_count: int = 0

class WebhookSystemStatusResponse(BaseModel):
    total_pending: int = 0
    pending_count: int = 0
    total_failed: int = 0
    failed_count: int = 0
    total_synced_today: int = 0
    has_offline_webhook: bool = False
    total_action_groups: int = 0
    online_count: int = 0
    offline_count: int = 0
    open_circuit_count: int = 0
    action_groups: List[WebhookHealthStatusResponse] = []

# ==========================================
# 11. Search Shortcut Schemas (Lối tắt tìm kiếm lịch sử)
# ==========================================
class SearchShortcutBase(BaseModel):
    name: str
    camera_id: Optional[int] = None
    zone_code: Optional[str] = None
    vehicle_type: Optional[str] = None
    vehicle_view: Optional[str] = None
    vehicle_classification: Optional[str] = None
    action_status: Optional[str] = None
    plate_number: Optional[str] = None
    color: str = 'blue'
    icon: str = 'fa-filter'
    order_index: int = 0
    is_active: bool = True

class SearchShortcutCreate(SearchShortcutBase):
    pass

class SearchShortcutUpdate(BaseModel):
    name: Optional[str] = None
    camera_id: Optional[int] = None
    zone_code: Optional[str] = None
    vehicle_type: Optional[str] = None
    vehicle_view: Optional[str] = None
    vehicle_classification: Optional[str] = None
    action_status: Optional[str] = None
    plate_number: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None
    order_index: Optional[int] = None
    is_active: Optional[bool] = None

class SearchShortcutResponse(SearchShortcutBase):
    id: int
    camera_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)




# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str



# ==========================================
# 12. Person Monitoring Event Type & Schedule Schemas
# ==========================================
class PersonEventTypeBase(BaseModel):
    code: Optional[str] = None
    name: str
    description: Optional[str] = None
    color: str = "amber"
    is_active: bool = True

class PersonEventTypeCreate(PersonEventTypeBase):
    pass

class PersonEventTypeUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    color: Optional[str] = None
    is_active: Optional[bool] = None

class PersonEventTypeResponse(BaseModel):
    id: int
    code: str
    name: str
    description: Optional[str] = None
    color: str = "amber"
    is_active: bool
    events_count: int = 0
    active_events_count: int = 0
    cameras_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)




# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str



class PersonMonitoringEventBase(BaseModel):
    event_type_id: int
    title: str
    summary: Optional[str] = None
    start_time: datetime
    end_time: datetime
    note: Optional[str] = None
    is_active: bool = True

class PersonMonitoringEventCreate(PersonMonitoringEventBase):
    pass

class PersonMonitoringEventUpdate(BaseModel):
    event_type_id: Optional[int] = None
    title: Optional[str] = None
    summary: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None

class PersonMonitoringEventResponse(BaseModel):
    id: int
    event_type_id: int
    event_type_name: Optional[str] = None
    event_type_color: Optional[str] = None
    title: str
    summary: Optional[str] = None
    start_time: datetime
    end_time: datetime
    note: Optional[str] = None
    is_active: bool
    status: str = "upcoming"  # active, upcoming, expired, disabled
    created_by: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)





# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str

# ==========================================
# 13. Known Person & Face Recognition Schemas
# ==========================================
class KnownPersonFaceResponse(BaseModel):
    id: int
    person_id: int
    image_path: str
    face_score: float = 0.0
    source: str = "upload"
    source_log_id: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class KnownPersonBase(BaseModel):
    person_code: Optional[str] = None
    full_name: str
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: bool = True


class KnownPersonCreate(KnownPersonBase):
    pass


class KnownPersonUpdate(BaseModel):
    person_code: Optional[str] = None
    full_name: Optional[str] = None
    department: Optional[str] = None
    group_type: Optional[str] = None
    custom_voice_text: Optional[str] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


class KnownPersonResponse(KnownPersonBase):
    id: int
    avatar_path: Optional[str] = None
    faces_count: int = 0
    appearance_cache_count: int = 0
    faces: List[KnownPersonFaceResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainFromLogsRequest(BaseModel):
    log_ids: List[int]
    person_id: Optional[int] = None
    new_person_name: Optional[str] = None
    person_code: Optional[str] = None
    department: Optional[str] = None
    group_type: str = "STAFF"
    custom_voice_text: Optional[str] = None
    update_existing_logs: bool = True


class TrainFromLogsResponse(BaseModel):
    person_id: int
    full_name: str
    person_code: Optional[str] = None
    created_new_person: bool = False
    faces_trained: int = 0
    appearance_cached: int = 0
    logs_updated: int = 0
    message: str


