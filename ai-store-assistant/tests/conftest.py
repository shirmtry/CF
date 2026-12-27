from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from store_assistant.config import Settings
from store_assistant.storage.database import Database


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    s = Settings(
        project_root=PROJECT_ROOT,
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        log_dir=tmp_path / "logs",
        models_dir=tmp_path / "models",
        evidence_retention_days=30,
        evidence_max_per_track=4,
    )
    s.ensure_dirs()
    return s


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "data" / "test.db")
    database.init_schema()
    return database


@pytest.fixture()
def frame_bgr():
    import numpy as np

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    frame[:, :] = (40, 40, 40)
    return frame
