"""Pydantic models for API requests and responses (spec 3.7)."""

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .transforms import RANGES

Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{64}$", to_lower=True)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Media(BaseModel):
    id: str
    kind: Literal["original", "derived"]
    display_name: str
    format: Literal["jpeg", "png"]
    width: int
    height: int
    size_bytes: int
    sha256: str
    created_at: str


class ReferenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Label
    media_id: UUID | None = None
    sha256: Sha256Hex | None = None

    @model_validator(mode="after")
    def exactly_one_source(self) -> "ReferenceCreate":
        if (self.media_id is None) == (self.sha256 is None):
            raise ValueError("Provide exactly one of media_id or sha256.")
        return self


class IntegrityCheck(BaseModel):
    id: str
    reference_id: str
    candidate_name: str
    candidate_sha256: str
    candidate_size: int
    result: Literal["match", "mismatch"]
    created_at: str


class Reference(BaseModel):
    id: str
    label: str
    sha256: str
    source_media_id: str | None
    created_at: str


class ReferenceDetail(Reference):
    checks: list[IntegrityCheck] = Field(default_factory=list)


class VerificationResult(BaseModel):
    check_id: str
    result: Literal["match", "mismatch"]
    reference_sha256: str
    candidate_sha256: str
    candidate_size: int


class ModelInfo(BaseModel):
    name: str
    sha256: str


class ModelStatus(ModelInfo):
    loaded: bool


class HealthStatus(BaseModel):
    status: Literal["ok"]
    model: ModelStatus
    demo_available: bool


class Detection(BaseModel):
    class_id: int
    label: str
    score: float  # model confidence, not measured accuracy
    box: list[float]  # [x1, y1, x2, y2] in canonical image pixels


class DetectionRun(BaseModel):
    id: str
    media_id: str
    model: ModelInfo
    config: dict[str, Any]
    detections: list[Detection]
    count: int
    inference_ms: float
    created_at: str


def _range(transform_type: str) -> Any:
    low, high = RANGES[transform_type]
    return Field(ge=low, le=high, allow_inf_nan=False)


class BrightnessTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["brightness"]
    value: Annotated[float, _range("brightness")]


class ContrastTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["contrast"]
    value: Annotated[float, _range("contrast")]


class BlurTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["blur"]
    value: Annotated[float, _range("blur")]


Transform = Annotated[BrightnessTransform | ContrastTransform | BlurTransform, Field(discriminator="type")]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class ExperimentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media_id: UUID
    transform: Transform


class ExperimentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["saved"]
    notes: Notes | None = None


class MatchedPair(BaseModel):
    label: str
    baseline_index: int
    experiment_index: int
    iou: float
    baseline_score: float
    experiment_score: float
    score_change: float


class ClassCount(BaseModel):
    baseline: int
    experiment: int


class InvalidCount(BaseModel):
    baseline: int
    experiment: int


class Comparison(BaseModel):
    iou_threshold: float
    matched: list[MatchedPair]
    baseline_only: list[int]  # indices into baseline.detections
    experiment_only: list[int]  # indices into experiment.detections
    invalid: InvalidCount
    class_counts: dict[str, ClassCount]


class TransformApplied(BaseModel):
    type: Literal["brightness", "contrast", "blur"]
    value: float


class Experiment(BaseModel):
    id: str
    status: Literal["draft", "saved"]
    transform: TransformApplied
    original: Media
    derived: Media
    baseline: DetectionRun
    experiment: DetectionRun
    comparison: Comparison
    notes: str | None
    created_at: str
    saved_at: str | None


class ExperimentSummary(BaseModel):
    id: str
    transform: TransformApplied
    original_media_id: str
    derived_media_id: str
    original_display_name: str
    baseline_count: int
    experiment_count: int
    matched_count: int
    notes: str | None
    created_at: str
    saved_at: str


class ExperimentPage(BaseModel):
    items: list[ExperimentSummary]
    total: int
