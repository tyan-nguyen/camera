# ANPR & Person Monitoring System — Developer API Documentation

> **Version:** `2.0.0`  
> **Framework:** FastAPI (Python)  
> **Base URL:** `http://<host>:8000`  
> **Interactive Docs (Auto-generated):** Swagger UI `/docs` · ReDoc `/redoc` · OpenAPI JSON `/openapi.json`

---

## Mục lục

1. [Xác thực & Phân quyền (Auth & RBAC)](#1-xác-thực--phân-quyền-auth--rbac)
2. [Quy ước chung, Mã lỗi & Enums](#2-quy-ước-chung-mã-lỗi--enums)
3. [Authentication (`/api/v1/auth`)](#3-authentication-apiv1auth)
4. [User Management (`/api/v1/users`)](#4-user-management-apiv1users)
5. [Cameras & Live Stream (`/api/v1/cameras`)](#5-cameras--live-stream-apiv1cameras)
6. [Action Groups & Webhooks (`/api/v1/action-groups`)](#6-action-groups--webhooks-apiv1action-groups)
7. [Vehicle Logs History (`/api/v1/vehicle-logs`)](#7-vehicle-logs-history-apiv1vehicle-logs)
8. [Person Detection History (`/api/v1/person-logs`)](#8-person-detection-history-apiv1person-logs)
9. [Person Monitoring Schedules (`/api/v1/person-event-types` & `/api/v1/person-monitoring-events`)](#9-person-monitoring-schedules)
10. [Known Persons & Face Recognition (`/api/v1/known-persons`)](#10-known-persons--face-recognition-apiv1known-persons)
11. [Video Playback & Exports (`/api/v1/playback`)](#11-video-playback--exports-apiv1playback)
12. [Search Shortcuts (`/api/v1/search-shortcuts`)](#12-search-shortcuts-apiv1search-shortcuts)
13. [Device Tokens & FCM Push (`/api/v1/devices`)](#13-device-tokens--fcm-push-apiv1devices)
14. [System Settings (`/api/v1/settings`)](#14-system-settings-apiv1settings)
15. [Webhook Synchronization & Health (`/api/v1/webhook-sync`)](#15-webhook-synchronization--health-apiv1webhook-sync)
16. [Text to Speech (`/api/v1/tts`)](#16-text-to-speech-apiv1tts)
17. [External Integration API (`/api/external/v1`)](#17-external-integration-api-apiexternalv1)
18. [WebSocket Realtime Events (`/ws/events`)](#18-websocket-realtime-events-wsevents)
19. [Static Files & Web UI](#19-static-files--web-ui)

---

## 1. Xác thực & Phân quyền (Auth & RBAC)

### 1.1 Internal API Token (`/api/v1/*` và `/ws/events`)

Hệ thống sử dụng token dạng `<base64url(payload)>.<base64url(HMAC-SHA256)>` có thời hạn **7 ngày** (`604800` giây).

Client có thể gửi token theo thứ tự ưu tiên:
1. **Header:** `Authorization: Bearer <access_token>`
2. **Cookie:** `access_token=<access_token>` (tự động set khi gọi `POST /api/v1/auth/login`)
3. **Query Parameter:** `?token=<access_token>` (tiện cho `<img src>`, MJPEG stream, `<video>`, WebSocket)

### 1.2 External Integration API Key (`/api/external/v1/*`)

Cấu hình qua biến môi trường `EXTERNAL_API_KEY` trong `.env`. Nếu để trống, mạng nội bộ được phép truy cập mở. Nếu có cấu hình, truyền theo thứ tự:
1. **Header:** `X-API-Key: <key>`
2. **Header:** `Authorization: Bearer <key>`
3. **Query Parameter:** `?api_key=<key>`

### 1.3 Vai trò người dùng (RBAC)

| Role | Giá trị | Quyền hạn |
| :--- | :--- | :--- |
| **Admin** | `admin` | Toàn quyền hệ thống, tất cả camera, quản lý user, cấu hình hệ thống, thùng rác, xóa vĩnh viễn. |
| **Quản lý** | `quan_ly` | Chỉ truy cập các camera được gán (`assigned_camera_ids`). Xem/sửa/xóa mềm log xe & người, quản lý người quen, lối tắt tìm kiếm, theo dõi/retry webhook sync. |
| **Người dùng** | `user` | Chỉ xem camera và lịch sử sự kiện của các camera được gán; xuất Excel; đăng ký FCM token. |
| **Quan sát viên** | `quan_sat` | **Chỉ xem** Live Stream/Snapshot (không vẽ overlay ROI) & Playback của camera được gán. Không xem được lịch sử sự kiện (`vehicle-logs`, `person-logs`), không nhận sự kiện WebSocket. |

---

## 2. Quy ước chung, Mã lỗi & Enums

### 2.1 Format phản hồi lỗi

```json
{
  "detail": "Thông báo lỗi chi tiết bằng tiếng Việt"
}
```

| HTTP Status | Ý nghĩa |
| :--- | :--- |
| `200 OK` / `201 Created` / `204 No Content` | Thành công |
| `206 Partial Content` | Stream video MP4 theo byte-range |
| `400 Bad Request` | Dữ liệu đầu vào không hợp lệ / trùng mã / thiếu tham số |
| `401 Unauthorized` | Thiếu token, token hết hạn hoặc sai API key |
| `403 Forbidden` | Không đủ vai trò (role) hoặc không có quyền truy cập `camera_id` |
| `404 Not Found` | Không tìm thấy tài nguyên / file trên ổ đĩa |
| `416 Range Not Satisfiable` | Byte range vượt kích thước file video |
| `422 Unprocessable Entity` | Lỗi validate schema Pydantic |
| `500` / `503` | Lỗi server nội bộ hoặc `StreamManager` chưa sẵn sàng / camera offline |

### 2.2 Bảng Enums dùng chung

| Nhóm | Các giá trị hợp lệ |
| :--- | :--- |
| `role` | `admin`, `quan_ly`, `user`, `quan_sat` |
| `camera_function` | `ANPR`, `PERSON_DETECTION`, `PERSON_PRESENCE`, `ANPR_AND_PERSON`, `SURVEILLANCE` |
| `traffic_direction` | `TWO_WAY`, `OUT_FRONT_ONLY`, `IN_FRONT_ONLY`, `OUT_ALL`, `IN_ALL` |
| `vehicle_type` | `car`, `motorcycle`, `unknown` |
| `vehicle_view` | `front`, `rear`, `unknown` |
| `person_direction` | `IN`, `OUT`, `APPEAR` |
| `person_in_direction` | `TOP_TO_BOTTOM`, `BOTTOM_TO_TOP`, `LEFT_TO_RIGHT`, `RIGHT_TO_LEFT`, `ROI_ENTER_EXIT` |
| `person_direction_filter` | `BOTH`, `IN_ONLY`, `OUT_ONLY` |
| `auth_type` (ActionGroup) | `BEARER`, `API_KEY`, `NONE` |
| `push_condition` (ActionGroup) | `DEFAULT`, `WHEN_TRUE`, `WHEN_FALSE`, `NEVER` |
| `action_status` | `APPROVED`, `UNPLANNED`, `REJECTED`, `WARNING`, `INFO`, `ERROR` |
| `vehicle_classification` | `INTERNAL_VALID`, `INTERNAL_UNPLANNED`, `EXTERNAL_UNKNOWN` |
| `alert_level` | `normal`, `warning`, `danger` |
| `webhook_events` | Chuỗi phân tách dấu phẩy: `CREATE,UPDATE,DELETE,RESTORE` |
| `sync_status` | `SYNCED`, `PENDING_SYNC` |
| `group_type` (KnownPerson) | `STAFF`, `VIP`, `BLACKLIST`, `GUEST` (chuẩn hóa uppercase) |

---

## 3. Authentication (`/api/v1/auth`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/login` | Public | Đăng nhập, trả về token & set cookie `access_token` |
| `POST` | `/api/v1/auth/logout` | Public | Xóa cookie `access_token` |
| `GET` | `/api/v1/auth/me` | Authenticated | Lấy thông tin user đang đăng nhập |
| `PUT` | `/api/v1/auth/change-password` | Authenticated | Đổi mật khẩu tài khoản hiện tại |

### `POST /api/v1/auth/login`

- **Request Body (`UserLoginRequest`):**
  ```json
  {
    "username": "admin",
    "password": "your_password"
  }
  ```
- **Response `200 OK`:**
  ```json
  {
    "access_token": "<payload_b64>.<sig_b64>",
    "token_type": "bearer",
    "user": {
      "id": 1,
      "username": "admin",
      "full_name": "Administrator",
      "role": "admin",
      "is_active": true,
      "assigned_camera_ids": [1, 2],
      "created_at": "2026-01-01T00:00:00",
      "updated_at": "2026-01-01T00:00:00"
    }
  }
  ```
- **Errors:** `401` sai tài khoản/mật khẩu; `403` tài khoản bị khóa (`is_active=false`).

### `POST /api/v1/auth/logout`
- **Response `200 OK`:** `{"message": "Đã đăng xuất thành công."}`

### `GET /api/v1/auth/me`
- **Response `200 OK`:** Object `UserResponse`.

### `PUT /api/v1/auth/change-password`
- **Request Body (`UserChangePassword`):**
  ```json
  {
    "old_password": "old_pass",
    "new_password": "new_pass_min_4_chars"
  }
  ```
- **Response `200 OK`:** `{"message": "Đổi mật khẩu thành công!"}`
- **Errors:** `400` mật khẩu cũ sai hoặc mật khẩu mới < 4 ký tự.

---

## 4. User Management (`/api/v1/users`)

Tất cả endpoint trong nhóm này yêu cầu quyền **`admin`**.

| Method | Endpoint | Status | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/users` | `200` | Danh sách toàn bộ người dùng (`List[UserResponse]`) |
| `POST` | `/api/v1/users` | `201` | Tạo tài khoản mới |
| `PUT` | `/api/v1/users/{user_id}` | `200` | Cập nhật thông tin, quyền, mật khẩu, camera được gán |
| `DELETE` | `/api/v1/users/{user_id}` | `204` | Xóa tài khoản (không thể tự xóa chính mình) |

### `POST /api/v1/users`
- **Request Body (`UserCreate`):**
  ```json
  {
    "username": "manager01",
    "full_name": "Nguyễn Văn A",
    "password": "secret",
    "role": "quan_ly",
    "is_active": true,
    "assigned_camera_ids": [1, 2, 3]
  }
  ```
- **Response `201 Created`:** `UserResponse`.

### `PUT /api/v1/users/{user_id}`
- **Request Body (`UserUpdate` — tất cả field đều optional):**
  `full_name`, `password`, `role`, `is_active`, `assigned_camera_ids`.
- **Ràng buộc:** Không thể tự khóa chính mình; không thể hạ quyền tài khoản Admin active duy nhất.

### `DELETE /api/v1/users/{user_id}`
- **Response `204 No Content`**.

---

## 5. Cameras & Live Stream (`/api/v1/cameras`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/cameras` | Authenticated | Danh sách camera theo phân quyền user |
| `GET` | `/api/v1/cameras/zones` | Public | Danh sách các vùng (`zone_code`, `zone_name`) duy nhất |
| `GET` | `/api/v1/cameras/{camera_id}` | Authenticated (+ quyền cam) | Chi tiết 1 camera |
| `POST` | `/api/v1/cameras` | `admin` | Thêm mới camera và tự động start stream nếu `is_active=true` |
| `PUT` | `/api/v1/cameras/{camera_id}` | `admin` | Cập nhật cấu hình camera & áp dụng runtime |
| `POST` | `/api/v1/cameras/{camera_id}/toggle-recording` | `admin` | Bật/Tắt nhanh ghi hình video liên tục |
| `DELETE` | `/api/v1/cameras/{camera_id}` | `admin` | Dừng stream và xóa camera (`204`) |
| `GET` | `/api/v1/cameras/{camera_id}/snapshot` | Authenticated (+ quyền cam) | Chụp ảnh JPEG tức thời |
| `GET` | `/api/v1/cameras/{camera_id}/stream` | Authenticated (+ quyền cam) | Luồng MJPEG trực tiếp (`multipart/x-mixed-replace`) |
| `PUT` | `/api/v1/cameras/reorder` | `admin` | Cập nhật `display_order` hàng loạt |
| `POST` | `/api/v1/cameras/{camera_id}/move` | `admin` | Di chuyển thứ tự hiển thị (`?direction=up\|down`) |

> **Lưu ý cho Dev về route ordering:** Trong `routes/camera.py`, `PUT /api/v1/cameras/{camera_id}` đang được khai báo trước `PUT /api/v1/cameras/reorder`. Do `{camera_id: int}` parse kiểu `int`, FastAPI có thể trả `422` khi gọi `PUT /api/v1/cameras/reorder` nếu không đặt route tĩnh `/reorder` lên trước `/{camera_id}`. Hãy lưu ý khi gọi hoặc bảo trì router này.

### `GET /api/v1/cameras`
- **Query Params:**
  - `zone_code` *(string, optional)*: VD `TRUONGLAI`, `KHO_BAI`, `GS_PHONGTHI`, hoặc `ALL`
  - `camera_function` *(string, optional)*: `ANPR`, `PERSON_DETECTION`, `PERSON_PRESENCE`, `ANPR_AND_PERSON`, `SURVEILLANCE`, hoặc `ALL`
- **Lưu ý phân quyền:** User có role `quan_sat` sẽ nhận `detection_zone`, `action_group_name`, `action_group_front_name`, `action_group_rear_name` là `null`.

### `POST /api/v1/cameras` & `PUT /api/v1/cameras/{camera_id}`
- **Request Body (`CameraCreate` / `CameraUpdate`):**
  ```json
  {
    "camera_name": "Cổng Chính",
    "camera_code": "cong_chinh",
    "rtsp_url": "rtsp://user:pass@192.168.1.10:554/stream1",
    "target_fps": 6,
    "is_active": true,
    "is_recording": false,
    "display_order": 10,
    "zone_code": "TRUONGLAI",
    "zone_name": "Trường Lái",
    "camera_function": "ANPR",
    "action_group_id": 1,
    "action_group_front_id": null,
    "action_group_rear_id": null,
    "traffic_direction": "TWO_WAY",
    "detection_zone": "[[0.1,0.2],[0.9,0.2],[0.9,0.9],[0.1,0.9]]",
    "webhook_events": "CREATE,UPDATE",
    "person_cooldown_seconds": 15,
    "person_alert_enabled": true,
    "person_in_direction": "TOP_TO_BOTTOM",
    "person_direction_filter": "BOTH",
    "person_identify_enabled": false,
    "person_event_type_ids": [1, 2]
  }
  ```
- **Response:** `CameraResponse` (bao gồm thêm `id`, `action_group_name`, `action_group_front_name`, `action_group_rear_name`, `person_event_types`, `created_at`, `updated_at`).

### `GET /api/v1/cameras/{camera_id}/snapshot`
- **Query Params:**
  - `w` *(int, optional)*: Chiều rộng mong muốn (`120`–`1920`).
  - `q` *(int, optional, default `75`)*: Chất lượng JPEG (`30`–`95`).
  - `overlay` *(int, optional)*: `0` để tắt vẽ ROI/overlay; mặc định bật (`quan_sat` luôn bị tắt overlay).
  - `token` *(string, optional)*: Dùng khi nhúng trực tiếp vào thẻ `<img>`.
- **Response `200 OK`:** Binary `image/jpeg` kèm header `Cache-Control: no-store`.

### `GET /api/v1/cameras/{camera_id}/stream`
- **Query Params:** `overlay` (`0` để tắt overlay), `token`.
- **Response `200 OK`:** `multipart/x-mixed-replace; boundary=frame` (~12.5 fps, sleep `0.08s`).

### `PUT /api/v1/cameras/reorder`
- **Request Body (`CameraReorderRequest`):**
  ```json
  {
    "items": [
      {"id": 1, "display_order": 10},
      {"id": 2, "display_order": 20}
    ]
  }
  ```
- **Response `200 OK`:** `{"success": true, "message": "Đã cập nhật thứ tự hiển thị thành công."}`

### `POST /api/v1/cameras/{camera_id}/move`
- **Query Param:** `direction` *(required)*: `"up"` hoặc `"down"`.
- **Response `200 OK`:** `{"success": true}`

---

## 6. Action Groups & Webhooks (`/api/v1/action-groups`)

Quản lý các nhóm hành động gọi Webhook API đối tác sau khi nhận diện biển số.

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/action-groups` | `admin`, `quan_ly` | Danh sách tất cả nhóm hành động |
| `GET` | `/api/v1/action-groups/{group_id}` | `admin`, `quan_ly` | Chi tiết 1 nhóm hành động |
| `POST` | `/api/v1/action-groups` | `admin` | Tạo mới nhóm hành động (`201`) |
| `PUT` | `/api/v1/action-groups/{group_id}` | `admin` | Cập nhật & tự động reset Circuit Breaker |
| `DELETE` | `/api/v1/action-groups/{group_id}` | `admin` | Xóa nhóm (gỡ gán khỏi camera, trả `204`) |
| `POST` | `/api/v1/action-groups/{group_id}/test` | `admin` | Gọi thử Webhook với biển số mẫu |
| `POST` | `/api/v1/action-groups/{group_id}/reset-circuit` | `admin` | Reset thủ công Circuit Breaker về `CLOSED` / `ONLINE` |

### `POST /api/v1/action-groups` & `PUT /api/v1/action-groups/{group_id}`
- **Request Body (`ActionGroupCreate` / `ActionGroupUpdate`):**
  ```json
  {
    "name": "Kiểm tra đăng ký lịch",
    "code": "KIEM_TRA_LICH",
    "api_url": "https://partner.example.com/api/check-plate",
    "http_method": "POST",
    "headers_json": "{\"X-Custom\": \"value\"}",
    "auth_token": "secret_token",
    "auth_type": "BEARER",
    "description": "Gọi API trường lái kiểm tra lịch xe",
    "apply_car": true,
    "apply_motorcycle": true,
    "push_condition": "DEFAULT",
    "is_active": true
  }
  ```

### `POST /api/v1/action-groups/{group_id}/test`
- **Request Body (`ActionGroupTestRequest`):**
  ```json
  {
    "plate_number": "51A-12345",
    "vehicle_view": "front",
    "vehicle_type": "car"
  }
  ```
- **Response `200 OK` (`ActionGroupTestResponse`):**
  ```json
  {
    "success": true,
    "status_code": 200,
    "raw_response": "{...}",
    "parsed_result": {},
    "normalized_status": "APPROVED",
    "vehicle_classification": "INTERNAL_VALID",
    "barrier_action": "OPEN",
    "summary": "Xe hợp lệ",
    "message": "OK",
    "alert_level": "normal"
  }
  ```

### `POST /api/v1/action-groups/{group_id}/reset-circuit`
- **Response `200 OK`:**
  ```json
  {
    "success": true,
    "message": "Đã đặt lại ngắt mạch cho nhóm '...' về ONLINE thành công.",
    "circuit_state": "CLOSED",
    "status": "ONLINE"
  }
  ```

---

## 7. Vehicle Logs History (`/api/v1/vehicle-logs`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/vehicle-logs` | Optional (`quan_sat` trả rỗng; `is_deleted=true` chỉ `admin`) | Tìm kiếm & phân trang lịch sử nhận diện xe |
| `GET` | `/api/v1/vehicle-logs/export-excel` | Authenticated (trừ `quan_sat`) | Xuất báo cáo Excel (`.xlsx`, tối đa 10.000 dòng) |
| `GET` | `/api/v1/vehicle-logs/lookup-plate-by-number` | `admin`, `quan_ly` | Tra cứu biển số từ mã số xe sát hạch qua API đối tác |
| `PUT` | `/api/v1/vehicle-logs/{log_id}` | `admin`, `quan_ly` (+ quyền cam) | Chỉnh sửa biển số/trạng thái, gọi Webhook UPDATE & phát WS |
| `POST` | `/api/v1/vehicle-logs/{log_id}/recapture-images` | `admin` | Cập nhật lại ảnh toàn cảnh & ảnh crop từ base64 (giữ ảnh gốc) |
| `GET` | `/api/v1/vehicle-logs/trash/count` | `admin` | Đếm số sự kiện trong thùng rác |
| `DELETE` | `/api/v1/vehicle-logs/trash/empty` | `admin` | Xóa vĩnh viễn toàn bộ thùng rác (không gọi webhook) |
| `POST` | `/api/v1/vehicle-logs/trash/batch-restore` | `admin` | Khôi phục hàng loạt từ thùng rác (gọi Webhook RESTORE) |
| `POST` | `/api/v1/vehicle-logs/trash/batch-permanent-delete` | `admin` | Xóa vĩnh viễn hàng loạt trong thùng rác |
| `POST` | `/api/v1/vehicle-logs/batch-delete` | `admin`, `quan_ly` | Xóa mềm hàng loạt (chuyển vào thùng rác & gọi Webhook DELETE) |
| `DELETE` | `/api/v1/vehicle-logs/{log_id}` | `admin`, `quan_ly` (+ quyền cam) | Xóa mềm 1 bản ghi & gọi Webhook DELETE |
| `POST` | `/api/v1/vehicle-logs/{log_id}/restore` | `admin` | Khôi phục 1 bản ghi từ thùng rác & gọi Webhook RESTORE |
| `DELETE` | `/api/v1/vehicle-logs/{log_id}/permanent` | `admin` | Xóa vĩnh viễn 1 bản ghi khỏi DB (`204`, không gọi webhook) |

### `GET /api/v1/vehicle-logs` & `GET /api/v1/vehicle-logs/export-excel`
- **Query Params lọc dùng chung:**
  - `plate_number` *(string)*: Tìm tương đối (`LIKE %...%`)
  - `camera_id` *(string)*: ID camera hoặc `ALL`
  - `zone_code` *(string)*: Mã vùng hoặc `ALL`
  - `action_group_id` *(int)*: ID nhóm hành động
  - `action_status` *(string)*: `APPROVED`, `UNPLANNED`, `REJECTED`, `WARNING`, `INFO`, hoặc `ALL`
  - `vehicle_classification` *(string)*: `INTERNAL_VALID`, `INTERNAL_UNPLANNED`, `EXTERNAL_UNKNOWN`, hoặc `ALL`
  - `vehicle_view` *(string)*: `front`, `rear`, `unknown`, hoặc `all`
  - `vehicle_type` *(string)*: `car`, `motorcycle`, hoặc `all`
  - `start_date`, `end_date` *(string)*: Hỗ trợ `YYYY-MM-DD`, `YYYY-MM-DD HH:MM`, `YYYY-MM-DD HH:MM:SS`, ISO 8601
  - `is_deleted` *(bool, default `false`)*: `true` để xem thùng rác (chỉ `admin`)
- **Query Params phân trang (chỉ `GET /api/v1/vehicle-logs`):**
  - `page` *(int, default `1`, `>= 1`)*
  - `page_size` *(int, default `20`, `1`–`100`)*
- **Response `GET /api/v1/vehicle-logs` (`PaginatedVehicleLogs`):**
  ```json
  {
    "total": 125,
    "page": 1,
    "page_size": 20,
    "items": [
      {
        "id": 1001,
        "camera_id": 1,
        "camera_name": "Cổng Chính",
        "plate_number": "51A-12345",
        "vehicle_view": "front",
        "vehicle_type": "car",
        "confidence_score": 0.96,
        "image_full_path": "/static/captures/2026/12/03/cam_1/full.webp",
        "image_plate_path": "/static/captures/2026/12/03/cam_1/plate.webp",
        "video_path": "/static/captures/2026/12/03/cam_1/clip.mp4",
        "zone_code": "TRUONGLAI",
        "action_group_id": 1,
        "action_group_name": "Kiểm tra lịch",
        "action_status": "APPROVED",
        "vehicle_classification": "INTERNAL_VALID",
        "action_result_raw": "{...}",
        "alert_level": "normal",
        "summary": "Xe hợp lệ",
        "is_edited": false,
        "original_plate_number": null,
        "original_vehicle_view": null,
        "original_image_full_path": null,
        "original_image_plate_path": null,
        "updated_by": null,
        "updated_at": null,
        "is_deleted": false,
        "deleted_at": null,
        "deleted_by": null,
        "sync_status": "SYNCED",
        "last_sync_at": "2026-12-03T10:00:01",
        "sync_error": null,
        "detected_at": "2026-12-03T10:00:00"
      }
    ]
  }
  ```

### `GET /api/v1/vehicle-logs/lookup-plate-by-number`
- **Query Param:** `number` *(string, required)* — Mã số xe sát hạch (VD: `01`, `12`).
- **Response `200 OK`:**
  ```json
  {
    "success": true,
    "plate_number": "51A-12345",
    "message": "Tìm thấy biển số [51A-12345] cho xe số [01]"
  }
  ```

### `PUT /api/v1/vehicle-logs/{log_id}`
- **Request Body (`VehicleLogUpdate` — tất cả optional):**
  `plate_number`, `vehicle_view`, `vehicle_type`, `summary`, `action_status`, `vehicle_classification`, `alert_level`, `video_path`.
- **Hành vi:** Lưu lại `original_plate_number` / `original_vehicle_view` ở lần sửa đầu tiên, đặt `is_edited=true`, gọi Webhook `UPDATE` (nếu cấu hình) và phát WebSocket event `vehicle_updated`.

### `POST /api/v1/vehicle-logs/{log_id}/recapture-images`
- **Request Body (`RecaptureImageRequest`):**
  ```json
  {
    "full_image_base64": "data:image/jpeg;base64,/9j/4AAQ...",
    "crop_box": { "x": 0.2, "y": 0.3, "width": 0.4, "height": 0.3 }
  }
  ```
  *(Tọa độ `crop_box` chuẩn hóa từ `0.0` đến `1.0`, optional.)*
- **Response `200 OK`:** `VehicleLogResponse` với đường dẫn ảnh mới (ảnh gốc được giữ trong `original_image_full_path` và `original_image_plate_path`).

### Batch Endpoints Body (`BatchDeleteLogsRequest`)
Áp dụng cho `POST /batch-delete`, `POST /trash/batch-restore`, `POST /trash/batch-permanent-delete`:
```json
{
  "log_ids": [101, 102, 103]
}
```

---

## 8. Person Detection History (`/api/v1/person-logs`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/person-logs` | Optional (`quan_sat` trả rỗng; `is_deleted=true` chỉ `admin`) | Tìm kiếm & phân trang lịch sử phát hiện người |
| `GET` | `/api/v1/person-logs/export-excel` | Authenticated (trừ `quan_sat`) | Xuất báo cáo Excel (`.xlsx`, tối đa 10.000 dòng) |
| `GET` | `/api/v1/person-logs/trash/count` | `admin` | Đếm số bản ghi trong thùng rác |
| `DELETE` | `/api/v1/person-logs/trash/empty` | `admin` | Xóa vĩnh viễn toàn bộ thùng rác |
| `POST` | `/api/v1/person-logs/batch-delete` | `admin`, `quan_ly` | Xóa mềm hàng loạt (`BatchDeleteLogsRequest`) |
| `POST` | `/api/v1/person-logs/trash/batch-restore` | `admin` | Khôi phục hàng loạt (`BatchDeleteLogsRequest`) |
| `POST` | `/api/v1/person-logs/trash/batch-permanent-delete` | `admin` | Xóa vĩnh viễn hàng loạt (`BatchDeleteLogsRequest`) |
| `DELETE` | `/api/v1/person-logs/{log_id}` | `admin`, `quan_ly` (+ quyền cam) | Xóa mềm 1 bản ghi & phát WS `person_deleted` |
| `POST` | `/api/v1/person-logs/{log_id}/restore` | `admin` | Khôi phục 1 bản ghi từ thùng rác |
| `DELETE` | `/api/v1/person-logs/{log_id}/permanent` | `admin` | Xóa vĩnh viễn 1 bản ghi (`204`) |

### `GET /api/v1/person-logs` & `GET /api/v1/person-logs/export-excel`
- **Query Params:**
  - `camera_id`, `zone_code`, `direction` (`IN`, `OUT`, `APPEAR`, `ALL`)
  - `keyword` *(string)*: Tìm trong `summary`, `monitoring_event_title`, `person_name`, `person_code`
  - `start_date`, `end_date` *(string)*
  - `monitoring_event_id` *(int)*: Lọc theo lịch giám sát
  - `identity_filter` *(string)*: `ALL`, `KNOWN`, `UNIDENTIFIED`, `UNKNOWN_FACE`
  - `known_person_id` *(int)*: Lọc theo hồ sơ người quen
  - `is_deleted` *(bool, default `false`)*
  - `page` (`>= 1`), `page_size` (`1`–`100`) — chỉ áp dụng cho `GET /api/v1/person-logs`
- **Response (`PaginatedPersonLogs`):** Mỗi phần tử `PersonLogResponse` gồm:
  `id`, `camera_id`, `camera_name`, `person_count`, `direction`, `confidence_score`, `image_full_path`, `image_crop_path`, `image_face_path`, `video_path`, `zone_code`, `alert_level`, `summary`, `monitoring_event_id`, `monitoring_event_title`, `known_person_id`, `person_name`, `person_code`, `identity_score`, `identify_method`, `detected_at`, `is_deleted`, `deleted_at`, `deleted_by`.

---

## 9. Person Monitoring Schedules

Prefix: `/api/v1` — Quản lý Loại sự kiện giám sát người và các khung giờ giám sát cụ thể. Mọi thay đổi đều tự động gọi `person_schedule_manager.reload_from_db()`.

### 9.1 Loại sự kiện giám sát (`/api/v1/person-event-types`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/person-event-types` | Authenticated | Danh sách loại sự kiện (`?include_inactive=true\|false`) |
| `POST` | `/api/v1/person-event-types` | `admin` | Tạo mới loại sự kiện (`201`, tự sinh `code` slug nếu bỏ trống) |
| `PUT` | `/api/v1/person-event-types/{event_type_id}` | `admin` | Cập nhật loại sự kiện |
| `DELETE` | `/api/v1/person-event-types/{event_type_id}` | `admin` | Xóa loại sự kiện & gỡ khỏi camera liên quan |

- **Request Body (`PersonEventTypeCreate` / `PersonEventTypeUpdate`):**
  ```json
  {
    "code": "THI_SAT_HACH",
    "name": "Thi sát hạch",
    "description": "Giám sát khu vực phòng thi",
    "color": "amber",
    "is_active": true
  }
  ```
- **Response (`PersonEventTypeResponse`):** Bổ sung `id`, `events_count`, `active_events_count`, `cameras_count`, `created_at`, `updated_at`.

### 9.2 Lịch sự kiện giám sát (`/api/v1/person-monitoring-events`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/person-monitoring-events` | Authenticated | Danh sách lịch giám sát (`?event_type_id=&status=&search=`) |
| `POST` | `/api/v1/person-monitoring-events` | `admin` | Tạo mới lịch giám sát (`201`) |
| `PUT` | `/api/v1/person-monitoring-events/{event_id}` | `admin` | Cập nhật lịch giám sát |
| `DELETE` | `/api/v1/person-monitoring-events/{event_id}` | `admin` | Xóa lịch giám sát |

- **Query Param `status`:** `active`, `upcoming`, `expired`, `disabled`, hoặc `all`.
- **Request Body (`PersonMonitoringEventCreate` / `PersonMonitoringEventUpdate`):**
  ```json
  {
    "event_type_id": 1,
    "title": "Kỳ thi sát hạch đợt 1",
    "summary": "Cấm người không phận sự",
    "start_time": "2026-12-03T07:00:00",
    "end_time": "2026-12-03T17:00:00",
    "note": "Ghi chú thêm",
    "is_active": true
  }
  ```
- **Ràng buộc:** `end_time` phải lớn hơn `start_time` (nếu không trả `400`).

---

## 10. Known Persons & Face Recognition (`/api/v1/known-persons`)

Quản lý danh bạ khuôn mặt nhân sự / người quen và huấn luyện từ ảnh lịch sử.

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/known-persons` | Authenticated | Danh sách hồ sơ (`?search=&group_type=&include_inactive=true`) |
| `POST` | `/api/v1/known-persons` | `admin`, `quan_ly` | Tạo mới hồ sơ người quen (`201`) |
| `PUT` | `/api/v1/known-persons/{person_id}` | `admin`, `quan_ly` | Cập nhật hồ sơ người quen |
| `DELETE` | `/api/v1/known-persons/{person_id}` | `admin`, `quan_ly` | Xóa hồ sơ và toàn bộ ảnh mẫu khuôn mặt |
| `POST` | `/api/v1/known-persons/{person_id}/faces` | `admin`, `quan_ly` | Upload 1 hoặc nhiều ảnh khuôn mặt (`multipart/form-data`) |
| `DELETE` | `/api/v1/known-persons/{person_id}/faces/{face_id}` | `admin`, `quan_ly` | Xóa 1 ảnh mẫu khuôn mặt |
| `POST` | `/api/v1/known-persons/train-from-logs` | `admin`, `quan_ly` | Gán danh tính & train khuôn mặt/trang phục từ `PersonLog` |

### `POST /api/v1/known-persons` & `PUT /api/v1/known-persons/{person_id}`
- **Request Body (`KnownPersonCreate` / `KnownPersonUpdate`):**
  ```json
  {
    "person_code": "NV001",
    "full_name": "Trần Văn B",
    "department": "Phòng Đào Tạo",
    "group_type": "STAFF",
    "custom_voice_text": "Xin chào thầy Trần Văn B",
    "note": "Giáo viên hướng dẫn",
    "is_active": true
  }
  ```
- **Response (`KnownPersonResponse`):** Gồm `id`, `avatar_path` (`/static/faces/...`), `faces_count`, `appearance_cache_count`, `faces: KnownPersonFaceResponse[]`, `created_at`, `updated_at`.

### `POST /api/v1/known-persons/{person_id}/faces`
- **Content-Type:** `multipart/form-data`
- **Field:** `files` (1 hoặc nhiều file ảnh JPEG/PNG/WEBP). Hệ thống tự phát hiện mặt, trích xuất vector embedding, lưu `.webp` vào `/static/faces/{person_id}/` và reload embedding.
- **Errors:** `400` nếu không có ảnh nào phát hiện được khuôn mặt rõ nét.

### `POST /api/v1/known-persons/train-from-logs`
- **Request Body (`TrainFromLogsRequest`):**
  ```json
  {
    "log_ids": [501, 502],
    "person_id": 12,
    "new_person_name": null,
    "person_code": null,
    "department": null,
    "group_type": "STAFF",
    "custom_voice_text": null,
    "update_existing_logs": true
  }
  ```
  *(Cung cấp `person_id` để gán vào người đã có, hoặc bỏ trống `person_id` và nhập `new_person_name` để tạo mới.)*
- **Response `200 OK` (`TrainFromLogsResponse`):**
  ```json
  {
    "person_id": 12,
    "full_name": "Trần Văn B",
    "person_code": "NV001",
    "created_new_person": false,
    "faces_trained": 2,
    "appearance_cached": 2,
    "logs_updated": 2,
    "message": "Đã gán 'Trần Văn B' và train thêm 2 mẫu khuôn mặt dài hạn + ghi nhớ 2 mẫu trang phục trong ca!"
  }
  ```

---

## 11. Video Playback & Exports (`/api/v1/playback`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/playback/timeline` | Optional (+ quyền cam nếu đã login) | Lấy timeline 24h (video blocks + sự kiện xe) theo ngày |
| `GET` | `/api/v1/playback/stream/{recording_id}` | Optional (+ quyền cam) | Stream MP4 hỗ trợ HTTP `206 Partial Content` (Range) |
| `GET` | `/api/v1/playback/locate` | Optional (+ quyền cam) | Định vị file video & `seek_offset_seconds` theo `timestamp` |
| `POST` | `/api/v1/playback/export` | Optional (+ quyền cam) | Cắt & ghép clip MP4 H.264 theo khoảng thời gian (tối đa 2 giờ) |
| `GET` | `/api/v1/playback/exports` | Public | Danh sách clip đã xuất gần đây (`?camera_id=&limit=20`) |
| `GET` | `/api/v1/playback/download/{export_id}` | Optional (+ quyền cam) | Tải xuống file MP4 clip đã xuất |
| `DELETE` | `/api/v1/playback/exports/{export_id}` | `admin`, `quan_ly` (+ quyền cam) | Xóa clip khỏi DB và ổ đĩa (`204`) |
| `GET` | `/api/v1/playback/storage-status` | Public | Kiểm tra dung lượng ổ đĩa & cấu hình retention |

### `GET /api/v1/playback/timeline`
- **Query Params:** `camera_id` *(int, required)*, `date` *(string, optional, `YYYY-MM-DD`, mặc định hôm nay)*.
- **Response (`PlaybackTimelineResponse`):**
  ```json
  {
    "camera_id": 1,
    "camera_name": "Cổng Chính",
    "date": "2026-12-03",
    "total_recordings": 24,
    "total_events": 15,
    "blocks": [
      {
        "id": 10,
        "start_time": "2026-12-03 08:00:00",
        "end_time": "2026-12-03 08:05:00",
        "start_seconds": 28800.0,
        "end_seconds": 29100.0,
        "duration_seconds": 300,
        "file_size_mb": 12.4
      }
    ],
    "events": [
      {
        "id": 1001,
        "detected_at": "2026-12-03 08:02:15",
        "seconds_in_day": 28935.0,
        "plate_number": "51A-12345",
        "action_status": "APPROVED",
        "alert_level": "normal",
        "image_full_url": "/static/captures/..."
      }
    ]
  }
  ```

### `GET /api/v1/playback/stream/{recording_id}`
- **Headers hỗ trợ:** `Range: bytes=0-1048575` → trả `206 Partial Content` với `Content-Range`, `Accept-Ranges: bytes`, `Content-Type: video/mp4`. Tự động transcode on-demand sang H.264 (`+faststart`) nếu codec gốc chưa tương thích trình duyệt.

### `GET /api/v1/playback/locate`
- **Query Params:** `camera_id` *(int, required)*, `timestamp` *(string, required, VD `2026-12-03 08:02:15`)*.
- **Response `200 OK`:**
  ```json
  {
    "recording_id": 10,
    "camera_id": 1,
    "start_time": "2026-12-03 08:00:00",
    "end_time": "2026-12-03 08:05:00",
    "duration_seconds": 300,
    "stream_url": "/api/v1/playback/stream/10",
    "seek_offset_seconds": 132.0
  }
  ```
  *(Tự động lùi `3.0` giây so với `timestamp` để người xem thấy rõ diễn biến trước sự kiện; nếu đang ghi hình sẽ tự rotate segment.)*

### `POST /api/v1/playback/export`
- **Request Body (`VideoExportRequest`):**
  ```json
  {
    "camera_id": 1,
    "start_time": "2026-12-03 08:00:00",
    "end_time": "2026-12-03 08:03:00",
    "title": "Sự cố cổng chính"
  }
  ```
- **Response `200 OK` (`VideoExportResponse`):** Trả về thông tin job kèm `download_url: "/api/v1/playback/download/{id}"`.

### `GET /api/v1/playback/storage-status`
- **Response `200 OK` (`StorageStatusResponse`):** `storage_path`, `total_gb`, `used_gb`, `free_gb`, `used_percent`, `recordings_size_gb`, `recordings_count`, `retention_days`, `auto_cleanup_disk`, `is_disk_low`.

---

## 12. Search Shortcuts (`/api/v1/search-shortcuts`)

Quản lý các nút lọc nhanh lịch sử sự kiện trên giao diện.

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/search-shortcuts` | Public | Danh sách lối tắt (`?all=false` chỉ lấy `is_active=true`; `?all=true` lấy tất cả) |
| `GET` | `/api/v1/search-shortcuts/{shortcut_id}` | Public | Chi tiết 1 lối tắt |
| `POST` | `/api/v1/search-shortcuts` | `admin`, `quan_ly` | Tạo mới lối tắt (`201`) |
| `PUT` | `/api/v1/search-shortcuts/{shortcut_id}` | `admin`, `quan_ly` | Cập nhật lối tắt |
| `DELETE` | `/api/v1/search-shortcuts/{shortcut_id}` | `admin`, `quan_ly` | Xóa lối tắt (`200`) |

- **Request Body (`SearchShortcutCreate` / `SearchShortcutUpdate`):**
  ```json
  {
    "name": "Xe lạ cổng chính",
    "camera_id": 1,
    "zone_code": "TRUONGLAI",
    "vehicle_type": "car",
    "vehicle_view": "front",
    "vehicle_classification": "EXTERNAL_UNKNOWN",
    "action_status": "WARNING",
    "plate_number": null,
    "color": "blue",
    "icon": "fa-filter",
    "order_index": 0,
    "is_active": true
  }
  ```

---

## 13. Device Tokens & FCM Push (`/api/v1/devices`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/devices/register` | Authenticated | Đăng ký / cập nhật FCM token cho user hiện tại |
| `POST` | `/api/v1/devices/unregister` | Authenticated | Hủy kích hoạt FCM token khi đăng xuất |
| `GET` | `/api/v1/devices` | `admin` | Danh sách toàn bộ thiết bị đã đăng ký |
| `POST` | `/api/v1/devices/test-push` | Authenticated | Gửi thông báo FCM thử nghiệm tới các thiết bị của user hiện tại |

### `POST /api/v1/devices/register` & `POST /api/v1/devices/unregister`
- **Request Body (`DeviceTokenCreate`):**
  ```json
  {
    "fcm_token": "eXaMpLe_FcM_tOkEn...",
    "device_name": "Samsung Galaxy S24",
    "platform": "android"
  }
  ```

### `POST /api/v1/devices/test-push`
- **Request Body (`DeviceTestPushRequest`):**
  ```json
  {
    "title": "Thử nghiệm Thông báo ANPR",
    "body": "Hệ thống kết nối Firebase Cloud Messaging (FCM) thành công!"
  }
  ```
- **Response `200 OK`:** `{"success": true, "target_tokens_count": 1, "fcm_response": {...}}`

---

## 14. System Settings (`/api/v1/settings`)

Tất cả endpoint trong nhóm này yêu cầu quyền **`admin`**.

| Method | Endpoint | Mô tả |
| :--- | :--- | :--- |
| `GET` | `/api/v1/settings` | Lấy toàn bộ cấu hình hệ thống (`SystemSettingsResponse`) |
| `PUT` | `/api/v1/settings` | Cập nhật một phần hoặc toàn bộ cấu hình (`SystemSettingsUpdate`) |
| `POST` | `/api/v1/settings/test-vision` | Kiểm tra kết nối AI Vision OCR (`lmstudio_api`, `openai_api`, `gemini_api`) |
| `POST` | `/api/v1/settings/test-vehicle-lookup` | Kiểm tra kết nối API tra cứu biển số theo mã xe sát hạch |

### Các trường cấu hình (`SystemSettingsResponse` / `SystemSettingsUpdate`)
- **OCR Engine:** `ocr_engine_type` (`yolo_local`, `lmstudio_api`, `openai_api`, `gemini_api`), `lmstudio_base_url`, `lmstudio_model_name`, `lmstudio_api_key`, `openai_api_key`, `openai_model_name`, `gemini_api_key`, `gemini_model_name`
- **Firebase Push:** `fcm_server_key`, `fcm_project_id`
- **Video & Storage:** `video_storage_path`, `video_segment_minutes`, `video_retention_days`, `auto_cleanup_disk`, `enable_event_video_clip`, `event_video_pre_seconds`, `event_video_post_seconds`
- **Tra cứu xe:** `vehicle_lookup_api_url`, `vehicle_lookup_api_token`

### `POST /api/v1/settings/test-vision`
- **Request Body (`TestVisionRequest`):** `engine_type`, `base_url`, `model_name`, `api_key`.

### `POST /api/v1/settings/test-vehicle-lookup`
- **Request Body (`TestVehicleLookupRequest`):** `api_url`, `api_token`, `test_number` (default `"01"`).

---

## 15. Webhook Synchronization & Health (`/api/v1/webhook-sync`)

Giám sát sức khỏe API đối tác (Circuit Breaker) và quản lý hàng đợi đồng bộ lại khi đối tác bị lỗi/offline.

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/webhook-sync/status` | `admin`, `quan_ly` | Tổng quan trạng thái Circuit Breaker & số lượng pending/failed/synced |
| `GET` | `/api/v1/webhook-sync/queue` | `admin`, `quan_ly` | Danh sách hàng đợi đồng bộ (phân trang & lọc) |
| `POST` | `/api/v1/webhook-sync/retry-all` | `admin`, `quan_ly` | Retry toàn bộ `PENDING`/`FAILED` & reset mọi Circuit Breaker |
| `POST` | `/api/v1/webhook-sync/{queue_id}/retry` | `admin`, `quan_ly` | Retry ngay 1 bản ghi trong hàng đợi |
| `DELETE` | `/api/v1/webhook-sync/{queue_id}` | `admin` | Hủy bỏ (đánh dấu `CANCELLED`) 1 bản ghi trong hàng đợi |
| `POST` | `/api/v1/webhook-sync/check-health` | `admin`, `quan_ly` | Ping kiểm tra sức khỏe trực tiếp tất cả ActionGroup đang active |

### `GET /api/v1/webhook-sync/queue`
- **Query Params:**
  - `status` *(string)*: `PENDING`, `FAILED`, `SUCCESS`, `CANCELLED`
  - `action_group_id` *(int)*
  - `event_action` *(string)*: `CREATE`, `UPDATE`, `DELETE`, `RESTORE`
  - `plate` hoặc `plate_number` *(string)*
  - `page` (`>= 1`), `page_size` (`1`–`100`)

---

## 16. Text to Speech (`/api/v1/tts`)

| Method | Endpoint | Auth / Role | Mô tả |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/tts` | Public | Sinh audio MP3 giọng đọc tiếng Việt (có RAM cache tối đa 200 cụm từ) |

- **Query Param:** `text` *(string, required)* — Nội dung cần đọc.
- **Response `200 OK`:** Binary `audio/mpeg` (`Cache-Control: public, max-age=86400`).

---

## 17. External Integration API (`/api/external/v1`)

Dành cho hệ thống bên thứ ba (Yii2, Desktop app, ERP...) tích hợp chụp ảnh trực tiếp từ camera. Xác thực qua `EXTERNAL_API_KEY` (xem [Mục 1.2](#12-external-integration-api-key-apiexternalv1)).

| Method | Endpoint | Mô tả |
| :--- | :--- | :--- |
| `GET` | `/api/external/v1/cameras` | Danh sách camera kèm `capture_url` và `capture_json_url` |
| `GET` | `/api/external/v1/cameras/{camera_identifier}/capture` | Chụp ảnh camera chỉ định (Binary JPEG hoặc JSON Base64) |
| `GET` | `/api/external/v1/cameras/{camera_identifier}/capture-json` | Chụp ảnh camera chỉ định dạng JSON Base64 |
| `GET` | `/api/external/v1/capture` | Shortcut chụp ảnh nhanh (`?camera=` hoặc mặc định camera active đầu tiên) |

### Quy tắc nhận diện `camera_identifier`
Hệ thống tìm camera linh hoạt theo thứ tự:
1. `"default"`, `"first"`, `"0"`, hoặc rỗng → Camera `is_active=true` đầu tiên theo `display_order`
2. Số nguyên → Tìm theo `Camera.id`
3. Chuỗi mã → Tìm theo `Camera.camera_code` (không phân biệt hoa thường)
4. Tên tương đối → Tìm theo `Camera.camera_name ILIKE %...%`

### Query Params cho các endpoint chụp ảnh
- `width` *(int, optional, `120`–`3840`)*: Resize chiều rộng ảnh
- `quality` *(int, default `80`, `30`–`95`)*: Chất lượng nén JPEG
- `overlay` *(int, default `0`)*: `0` ảnh mộc (khuyên dùng), `1` có vẽ ROI & nhãn
- `format` *(string, default `raw`)*: `raw` trả `image/jpeg` (kèm headers `X-Camera-Id`, `X-Camera-Code`, `X-Camera-Name`, `X-Capture-Timestamp`); `json` trả JSON chứa `image_base64`
- `fallback_offline` *(bool, default `true`)*: `true` trả ảnh placeholder offline nếu mất RTSP; `false` trả HTTP `503`
- `api_key` *(string, optional)*: Truyền khóa qua query khi nhúng trực tiếp vào thẻ `<img>`

### Ví dụ Response JSON (`capture-json` hoặc `?format=json`)
```json
{
  "success": true,
  "camera_id": 1,
  "camera_code": "CAM_01",
  "camera_name": "Cổng Chính",
  "timestamp": "2026-12-03T10:15:30.123456",
  "content_type": "image/jpeg",
  "size_bytes": 48210,
  "image_base64": "/9j/4AAQSkZJRgABAQAAAQ..."
}
```

---

## 18. WebSocket Realtime Events (`/ws/events`)

### Kết nối & Xác thực
- **URL:** `ws://<host>:8000/ws/events?token=<access_token>` (hoặc tự động dùng Cookie `access_token` trên trình duyệt).
- **Mã đóng kết nối:**
  - `1008` (Policy Violation): Chưa đăng nhập hoặc token không hợp lệ/hết hạn.
  - `1000` (Normal Closure): Tài khoản có role `quan_sat` (không nhận push sự kiện).

### Cấu trúc gói tin JSON
```json
{
  "event": "<event_name>",
  "data": { }
}
```

### Danh sách các Event Server phát xuống Client

| `event` | Nguồn phát | Mô tả & trường chính trong `data` |
| :--- | :--- | :--- |
| `vehicle_detected` | `notification_service` | Sự kiện nhận diện xe mới (chứa `id`, `camera_id`, `plate_number`, `action_status`, `alert_level`, `authorized_user_ids`, ảnh, summary...) |
| `vehicle_updated` | `routes/history.py` | Khi sửa biển số/trạng thái hoặc recapture ảnh cho `VehicleLog` |
| `vehicle_deleted` | `routes/history.py` | Xóa mềm 1 `VehicleLog` (`id`, `plate_number`) |
| `vehicle_restored` | `routes/history.py` | Khôi phục 1 `VehicleLog` từ thùng rác |
| `vehicle_batch_deleted` | `routes/history.py` | Xóa mềm hàng loạt (`deleted_count`, `ids`) |
| `vehicle_batch_restored` | `routes/history.py` | Khôi phục hàng loạt (`restored_count`, `ids`) |
| `vehicle_batch_permanently_deleted` | `routes/history.py` | Xóa vĩnh viễn hàng loạt (`deleted_count`, `ids`) |
| `vehicle_log_video_ready` | `event_video_manager` | Clip 10s của sự kiện xe đã render xong (`id`, `video_path`) |
| `vehicle_log_synced` | `webhook_sync_worker` | Bản ghi trong hàng đợi webhook đã đồng bộ thành công |
| `person_detected` | `notification_service` | Sự kiện phát hiện/nhận dạng người mới (kèm `authorized_user_ids`) |
| `person_deleted` | `routes/person_history.py` | Xóa mềm 1 `PersonLog` (`id`) |
| `person_log_video_ready` | `event_video_manager` | Clip 10s của sự kiện người đã render xong (`id`, `video_path`) |
| `webhook_queue_updated` | `webhook_service` / `webhook_sync_worker` | Trạng thái hàng đợi webhook thay đổi (`queue_id`, ...) |
| `webhook_health_changed` | `webhook_service` | Trạng thái `ONLINE`/`OFFLINE` hoặc Circuit Breaker của ActionGroup thay đổi |

> **Lưu ý cho Frontend/Mobile Client:** Các sự kiện `vehicle_detected` và `person_detected` có kèm mảng `authorized_user_ids`. Client nên lọc hiển thị theo `current_user.id` nếu không phải `admin`.

---

## 19. Static Files & Web UI

| Path | Mô tả |
| :--- | :--- |
| `GET /` | Trang giao diện Web Dashboard (`templates/index.html`) |
| `GET /static/captures/{path}` | Ảnh chụp toàn cảnh, ảnh biển số, ảnh crop người và clip sự kiện 10s |
| `GET /static/recordings/{path}` | File video ghi hình liên tục phân đoạn |
| `GET /static/exports/{path}` | File video clip đã cắt/trích xuất |
| `GET /static/faces/{path}` | Ảnh mẫu khuôn mặt trong danh bạ `KnownPerson` |
