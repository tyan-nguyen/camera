import c_env_helper
import os
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


class Settings:
    APP_NAME: str = "ANPR 5-Camera Monitoring System"
    DEBUG: bool = True

    # Database Settings (Chỉ sử dụng MySQL v8 anpr_db thực tế - Không dùng SQLite)
    USE_SQLITE: bool = False
    USE_SQLITE_FALLBACK: bool = False
    SQLITE_URL: str = ""

    # MySQL v8 Settings
    DB_HOST: str = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT: int = int(os.getenv("DB_PORT", 3306))
    DB_USER: str = os.getenv("DB_USER", "root")
    DB_PASSWORD: str = os.getenv("DB_PASSWORD", "")
    DB_NAME: str = os.getenv("DB_NAME", "anpr_db")

    @property
    def DATABASE_URL(self) -> str:
        return f"mysql+pymysql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?charset=utf8mb4"

    # Storage Paths
    BASE_DIR: str = os.path.dirname(os.path.abspath(__file__))
    STORAGE_DIR: str = os.path.join(BASE_DIR, "storage")
    CAPTURES_DIR: str = os.path.join(STORAGE_DIR, "captures")
    RECORDINGS_DIR: str = os.path.join(STORAGE_DIR, "recordings")
    EXPORTS_DIR: str = os.path.join(STORAGE_DIR, "exports")
    FACES_DIR: str = os.path.join(STORAGE_DIR, "faces")

    # AI Pipeline Settings
    YOLO_MODEL_PATH: str = os.path.join(BASE_DIR, "weights", "yolov8n_multitask.pt")
    TARGET_VRAM_MB: int = 3500
    WEBP_QUALITY: int = 85

    # Event Video Clip Settings (-5s to +5s)
    ENABLE_EVENT_VIDEO_CLIP: bool = True
    EVENT_VIDEO_PRE_SECONDS: int = 5
    EVENT_VIDEO_POST_SECONDS: int = 5

    # External Third-Party Integration API
    EXTERNAL_API_KEY: str = os.getenv("EXTERNAL_API_KEY", "")

settings = Settings()

os.makedirs(settings.CAPTURES_DIR, exist_ok=True)
os.makedirs(settings.RECORDINGS_DIR, exist_ok=True)
os.makedirs(settings.EXPORTS_DIR, exist_ok=True)
os.makedirs(settings.FACES_DIR, exist_ok=True)
