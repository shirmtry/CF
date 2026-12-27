"""Pydantic request models for the FastAPI layer."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from store_assistant.zones.geometry import validate_polygon, validate_zone_type


class StoreCreate(BaseModel):
    store_id: str = Field(min_length=1, max_length=100)
    name: str | None = None
    address: str = ""
    timezone: str = "Asia/Ho_Chi_Minh"


class CameraCreate(BaseModel):
    camera_id: str = Field(min_length=1, max_length=100)
    store_id: str = Field(min_length=1, max_length=100)
    name: str | None = None
    source_uri: str = ""
    location: str = ""


class ZoneCreate(BaseModel):
    store_id: str = Field(default="store-1", min_length=1, max_length=100)
    camera_id: str = Field(default="cam-1", min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=120)
    zone_type: str = "other"
    polygon: list[list[float]]
    color: str = "#2563eb"

    @field_validator("zone_type")
    @classmethod
    def _zone_type(cls, value: str) -> str:
        return validate_zone_type(value)

    @field_validator("polygon")
    @classmethod
    def _polygon(cls, value: list[list[float]]) -> list[list[float]]:
        points = validate_polygon(value)
        return [[x, y] for x, y in points]

    @field_validator("color")
    @classmethod
    def _color(cls, value: str) -> str:
        text = (value or "").strip()
        if not text.startswith("#") or len(text) not in (4, 7):
            raise ValueError("color must be a hex color like #2563eb")
        return text


class ZoneUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    zone_type: str | None = None
    polygon: list[list[float]] | None = None
    color: str | None = None

    @field_validator("zone_type")
    @classmethod
    def _zone_type(cls, value: str | None) -> str | None:
        return validate_zone_type(value) if value is not None else None

    @field_validator("polygon")
    @classmethod
    def _polygon(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is None:
            return None
        points = validate_polygon(value)
        return [[x, y] for x, y in points]

    @field_validator("color")
    @classmethod
    def _color(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text.startswith("#") or len(text) not in (4, 7):
            raise ValueError("color must be a hex color like #2563eb")
        return text


class PosAuditRequest(BaseModel):
    store_id: str = Field(min_length=1, max_length=100)
    camera_id: str | None = None
    run_id: str | None = None
    window_seconds: float | None = Field(default=None, gt=0, le=3600)
    dispatch_alerts: bool = True


class PipelineRunRequest(BaseModel):
    video_path: str = Field(min_length=1)
    store_id: str = Field(default="store-1", min_length=1, max_length=100)
    camera_id: str = Field(default="cam-1", min_length=1, max_length=100)
    max_frames: int | None = Field(default=None, ge=1)
    fps_override: float | None = Field(default=None, gt=0, le=240)
    auto_pos_audit: bool = True
    pos_audit_window_seconds: float | None = Field(default=None, gt=0, le=3600)
    wait: bool = False


class DemoRunRequest(BaseModel):
    store_id: str = Field(default="store-1", min_length=1, max_length=100)
    camera_id: str = Field(default="cam-1", min_length=1, max_length=100)
    frames: int = Field(default=40, ge=20, le=600)
    fps: float = Field(default=10.0, gt=0, le=120)
    create_pos: bool = True
    create_restricted_zone: bool = False


class AlertTestRequest(BaseModel):
    store_id: str = Field(default="store-1")
    message: str = Field(default="Test alert from AI Store Assistant")
    severity: str = "info"


def as_dict(model: BaseModel) -> dict[str, Any]:
    return model.model_dump()
