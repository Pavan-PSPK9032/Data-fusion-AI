from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=160)
    organization: str = Field(default="", max_length=160)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, Any]


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    organization: str | None = Field(default=None, max_length=160)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class DatasetOut(BaseModel):
    id: str
    name: str
    original_filename: str
    format: str
    size_bytes: int
    status: str
    error: str | None = None
    source: str = "upload"
    row_count: int = 0
    column_count: int = 0
    quality_score: float | None = None
    created_at: Any
    updated_at: Any

    @field_validator("quality_score", mode="before")
    @classmethod
    def _none(cls, v):
        return v


class ETLJobOut(BaseModel):
    id: str
    dataset_id: str
    status: str
    stage: str
    progress: int
    rows_extracted: int
    rows_loaded: int
    invalid_records: int
    duplicate_records: int
    duration_ms: int | None = None
    error: str | None = None
    logs: list = []
    started_at: Any = None
    finished_at: Any = None
    created_at: Any


class ReprocessRequest(BaseModel):
    sheet_name: str | None = None
    table_index: int | None = Field(default=None, ge=0)


class IntegrationRequest(BaseModel):
    left_dataset_id: str
    right_dataset_id: str
    how: Literal["inner", "left", "right", "full", "union"] = "inner"
    left_key: str | None = None
    right_key: str | None = None
    name: str | None = Field(default=None, max_length=240)


class IntegrationPreviewRequest(BaseModel):
    left_dataset_id: str
    right_dataset_id: str
    how: Literal["inner", "left", "right", "full", "union"] = "inner"
    left_key: str | None = None
    right_key: str | None = None


class SchemaOverride(BaseModel):
    semantic: str | None = None
    role: str | None = None
    confirmed: bool = True


class SchemaUpdateRequest(BaseModel):
    overrides: dict[str, SchemaOverride]


class InsightRequest(BaseModel):
    use_llm: bool = False


class ForecastRequest(BaseModel):
    measure: str | None = None
    horizon: int = Field(default=6, ge=1, le=24)
    model: Literal["auto", "linear", "random_forest"] = "auto"


class ReportRequest(BaseModel):
    format: Literal["pdf", "xlsx", "csv", "json"] = "pdf"
    title: str | None = Field(default=None, max_length=200)


class AnalysisSaveRequest(BaseModel):
    dataset_id: str
    kind: str = Field(max_length=40)
    title: str = Field(max_length=300)
    params: dict[str, Any] = {}
    result: dict[str, Any] = {}


class AdminUserUpdate(BaseModel):
    is_active: bool | None = None
    role: Literal["user", "admin"] | None = None
