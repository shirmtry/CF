"""Application settings loaded from environment variables (D: safe defaults)."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Repository/workspace root that contains the project (D:\CF). All writable
# project data must stay inside this directory.
WORKSPACE_ROOT = PROJECT_ROOT.parent
VALID_ENVIRONMENTS = ("demo", "development", "production")


def is_within_workspace(path: str | Path, root: str | Path | None = None) -> bool:
    """Lexical check (no filesystem access) that ``path`` stays inside the workspace root.

    Used before creating any directory so a misconfigured path can never write
    outside D:\\CF (for example to C:).
    """
    base = os.path.abspath(str(root or WORKSPACE_ROOT))
    candidate = os.path.abspath(str(path))
    base_n = os.path.normcase(base)
    cand_n = os.path.normcase(candidate)
    try:
        common = os.path.commonpath([base_n, cand_n])
    except ValueError:
        return False
    return common == base_n


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    if value:
        return Path(value).expanduser()
    return default


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer") from exc


def _env_float(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be a number") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"Environment variable {name} must be a finite number")
    return parsed


def _env_str(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE pairs from the project-local .env without overriding env vars.

    Only the D: project .env is read; secrets stay out of Git (.env is ignored).
    """
    env_file = path or (PROJECT_ROOT / ".env")
    if not env_file.is_file():
        return
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(slots=True)
class Settings:
    # Application environment: "demo" | "development" | "production".
    environment: str = field(default_factory=lambda: (_env_str("STORE_ASSISTANT_ENV", "development") or "development").lower())
    project_root: Path = PROJECT_ROOT
    data_dir: Path = field(default_factory=lambda: _env_path("STORE_ASSISTANT_DATA_DIR", PROJECT_ROOT / "data"))
    config_dir: Path = field(default_factory=lambda: _env_path("STORE_ASSISTANT_CONFIG_DIR", PROJECT_ROOT / "config"))
    log_dir: Path = field(default_factory=lambda: _env_path("STORE_ASSISTANT_LOG_DIR", PROJECT_ROOT / "logs"))
    models_dir: Path = field(default_factory=lambda: _env_path("STORE_ASSISTANT_MODELS_DIR", PROJECT_ROOT / "models"))
    yolo_model_path: Path | None = None
    expected_model_sha256: str | None = field(
        default_factory=lambda: _env_str("STORE_ASSISTANT_MODEL_SHA256")
    )

    # Detection
    det_conf: float = field(default_factory=lambda: _env_float("STORE_ASSISTANT_DET_CONF", 0.35))
    det_iou: float = field(default_factory=lambda: _env_float("STORE_ASSISTANT_DET_IOU", 0.45))
    yolo_device: str = field(default_factory=lambda: _env_str("STORE_ASSISTANT_YOLO_DEVICE", "cpu") or "cpu")
    yolo_imgsz: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_YOLO_IMGSZ", 640))
    person_class_id: int = 0

    # Tracker (ByteTrack)
    tracker_track_thresh: float = 0.5
    tracker_low_thresh: float = 0.1
    tracker_match_thresh: float = 0.8
    tracker_second_match_thresh: float = 0.5
    tracker_buffer: int = 30
    tracker_min_box_area: float = 10.0
    default_fps: float = 25.0

    # Analytics
    session_timeout_seconds: float = 5.0
    checkout_zone_type: str = "checkout"
    restricted_zone_type: str = "restricted"
    crowd_threshold: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_CROWD_THRESHOLD", 0))

    # Evidence
    evidence_retention_days: int = 30
    evidence_jpeg_quality: int = 85
    evidence_max_per_track: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_EVIDENCE_MAX_PER_TRACK", 4))

    # POS audit
    pos_correlation_window_seconds: float = 120.0
    pos_discount_ratio_warn: float = 0.3
    pos_discount_ratio_high: float = 0.5
    pos_total_tolerance: float = 0.05

    # API / notifiers
    api_key: str | None = field(default_factory=lambda: _env_str("STORE_ASSISTANT_API_KEY"))
    telegram_bot_token: str | None = field(default_factory=lambda: _env_str("STORE_ASSISTANT_TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str | None = field(default_factory=lambda: _env_str("STORE_ASSISTANT_TELEGRAM_CHAT_ID"))
    telegram_webhook_secret: str | None = field(
        default_factory=lambda: _env_str("STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET")
    )
    webhook_url: str | None = field(default_factory=lambda: _env_str("STORE_ASSISTANT_WEBHOOK_URL"))
    webhook_secret: str | None = field(default_factory=lambda: _env_str("STORE_ASSISTANT_WEBHOOK_SECRET"))
    pos_webhook_secret: str | None = field(default_factory=lambda: _env_str("STORE_ASSISTANT_POS_WEBHOOK_SECRET"))
    pos_webhook_max_bytes: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_POS_WEBHOOK_MAX_BYTES", 2 * 1024 * 1024))
    pos_clock_tolerance_seconds: float = field(
        default_factory=lambda: _env_float("STORE_ASSISTANT_POS_CLOCK_TOLERANCE_SECONDS", 300.0)
    )
    pos_webhook_receipt_retention_days: int = field(
        default_factory=lambda: _env_int("STORE_ASSISTANT_POS_WEBHOOK_RECEIPT_RETENTION_DAYS", 30)
    )
    max_request_bytes: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_MAX_REQUEST_BYTES", 12 * 1024 * 1024))

    # Disk capacity guard for readiness / health
    disk_min_free_mb: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_DISK_MIN_FREE_MB", 512))
    disk_min_free_percent: float = field(
        default_factory=lambda: _env_float("STORE_ASSISTANT_DISK_MIN_FREE_PERCENT", 5.0)
    )

    # HTTP retry policy (used for Telegram / webhook / provider calls)
    http_timeout_seconds: float = 10.0
    http_max_retries: int = 2
    http_backoff_base: float = 0.5
    http_backoff_max: float = 8.0
    http_max_retry_after: float = 60.0

    # Camera ingestion
    camera_reconnect_attempts: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_CAMERA_RECONNECT_ATTEMPTS", 3))
    camera_reconnect_base_delay: float = field(
        default_factory=lambda: _env_float("STORE_ASSISTANT_CAMERA_RECONNECT_BASE_DELAY", 0.25)
    )
    camera_reconnect_max_delay: float = field(
        default_factory=lambda: _env_float("STORE_ASSISTANT_CAMERA_RECONNECT_MAX_DELAY", 2.0)
    )
    camera_open_timeout_seconds: float = field(
        default_factory=lambda: _env_float("STORE_ASSISTANT_CAMERA_OPEN_TIMEOUT_SECONDS", 5.0)
    )
    camera_read_timeout_seconds: float = field(
        default_factory=lambda: _env_float("STORE_ASSISTANT_CAMERA_READ_TIMEOUT_SECONDS", 5.0)
    )
    camera_max_consecutive_failures: int = field(
        default_factory=lambda: _env_int("STORE_ASSISTANT_CAMERA_MAX_CONSECUTIVE_FAILURES", 3)
    )
    camera_queue_size: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_CAMERA_QUEUE_SIZE", 8))

    # Background jobs (persistent in SQLite)
    job_max_concurrent: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_JOB_MAX_CONCURRENT", 1))
    job_max_pending: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_JOB_MAX_PENDING", 16))
    job_max_history: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_JOB_MAX_HISTORY", 200))

    # Logging
    log_level: str = field(default_factory=lambda: (_env_str("STORE_ASSISTANT_LOG_LEVEL", "INFO") or "INFO").upper())
    log_max_bytes: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_LOG_MAX_BYTES", 5 * 1024 * 1024))
    log_backup_count: int = field(default_factory=lambda: _env_int("STORE_ASSISTANT_LOG_BACKUP_COUNT", 3))

    default_store_id: str = "store-1"
    default_camera_id: str = "cam-1"

    def __post_init__(self) -> None:
        self.environment = str(self.environment or "development").strip().lower()
        if self.environment not in VALID_ENVIRONMENTS:
            raise ValueError(
                f"STORE_ASSISTANT_ENV must be one of {', '.join(VALID_ENVIRONMENTS)}; got {self.environment!r}"
            )
        for attr in ("project_root", "data_dir", "config_dir", "log_dir", "models_dir"):
            setattr(self, attr, Path(getattr(self, attr)))
        if self.yolo_model_path is None:
            self.yolo_model_path = self.models_dir / "yolov8n.pt"
        else:
            self.yolo_model_path = Path(self.yolo_model_path)
        if self.expected_model_sha256 is not None:
            normalized = str(self.expected_model_sha256).strip().lower()
            self.expected_model_sha256 = normalized or None

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def demo_allowed(self) -> bool:
        return self.environment != "production"

    @property
    def work_dir(self) -> Path:
        return self.data_dir

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def pid_file(self) -> Path:
        return self.log_dir / "server.pid"

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        return cls()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "store_assistant.db"

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def videos_dir(self) -> Path:
        return self.data_dir / "videos"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    def ensure_dirs(self) -> None:
        directories = (
            self.data_dir,
            self.config_dir,
            self.log_dir,
            self.models_dir,
            self.evidence_dir,
            self.videos_dir,
            self.exports_dir,
            self.backups_dir,
        )
        for directory in directories:
            if not is_within_workspace(directory):
                raise ValueError(
                    f"Refusing to create directory outside workspace {WORKSPACE_ROOT}: {directory}"
                )
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)

    def public_dict(self) -> dict[str, object]:
        """Settings safe for logs/API: credentials are never included.

        NOTE: key names intentionally avoid the word "secret" and never carry
        credential values; only booleans/identifiers are exposed.
        """
        return {
            "environment": self.environment,
            "demo_allowed": self.demo_allowed,
            "project_root": str(self.project_root),
            "data_dir": str(self.data_dir),
            "config_dir": str(self.config_dir),
            "log_dir": str(self.log_dir),
            "models_dir": str(self.models_dir),
            "yolo_model_path": str(self.yolo_model_path),
            "db_path": str(self.db_path),
            "evidence_dir": str(self.evidence_dir),
            "backups_dir": str(self.backups_dir),
            "yolo_device": self.yolo_device,
            "det_conf": self.det_conf,
            "person_class_id": self.person_class_id,
            "crowd_threshold": self.crowd_threshold,
            "api_key_configured": bool(self.api_key),
            "telegram_configured": bool(self.telegram_bot_token and self.telegram_chat_id),
            "telegram_webhook_configured": bool(self.telegram_webhook_secret),
            "webhook_configured": bool(self.webhook_url),
            "webhook_signing_configured": bool(self.webhook_secret),
            "pos_webhook_configured": bool(self.pos_webhook_secret),
            "pos_webhook_receipt_retention_days": self.pos_webhook_receipt_retention_days,
            "expected_model_sha256_configured": bool(self.expected_model_sha256),
            "disk_min_free_mb": self.disk_min_free_mb,
            "disk_min_free_percent": self.disk_min_free_percent,
            "camera_queue_size": self.camera_queue_size,
            "job_max_concurrent": self.job_max_concurrent,
            "log_level": self.log_level,
        }
