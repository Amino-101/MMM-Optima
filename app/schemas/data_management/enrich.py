"""Schemas for derived channels: the transform catalog, enrichment, preview.

Parameter validation is **derived from the transform registry**, not restated
here. `TRANSFORMS` already declares every parameter with its type and bounds, so
a second copy in Pydantic classes would be two sources of truth that drift — the
same mistake that put three copies of `normalize_header` in the codebase.

The division of labour: this layer *rejects* a bad parameter with a message
naming the field and its range, because an API that silently clamps 1.5 to 0.95
answers a question the caller did not ask. `TransformService.resolve_params`
clamps instead, as a last line of defence for internal callers.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.data_management.transform_service import TRANSFORMS


# --------------------------------------------------------------------------- #
# Catalog — what the UI renders its controls from                              #
# --------------------------------------------------------------------------- #


class TransformParamSchema(BaseModel):
    """One parameter of one transform, with everything a control needs."""

    name: str
    kind: str = Field(description="float | int | bool")
    default: Any
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    label: str
    help: str = ""


class TransformationSchema(BaseModel):
    """One available transform.

    The UI is generic over this: a transform added to the registry appears in
    the picker with its own controls and its own explanation, with no frontend
    change — the same contract that lets a new connector appear in Settings.
    """

    # `model_fit` refers to the statistical model, not pydantic's `model_` namespace.
    model_config = ConfigDict(protected_namespaces=())

    id: str
    label: str
    family: str
    description: str
    params: List[TransformParamSchema] = Field(default_factory=list)
    #: control_ready | duplicates_model | collinear_with_source
    model_fit: str
    #: Shown verbatim next to the picker; explains the classification.
    model_fit_reason: str
    #: For `duplicates_model`, where the effect belongs instead.
    use_instead: Optional[str] = None


def transformation_catalog() -> List[TransformationSchema]:
    return [
        TransformationSchema(
            id=t.id, label=t.label, family=t.family, description=t.description,
            model_fit=t.model_fit.value, model_fit_reason=t.model_fit_reason,
            use_instead=t.use_instead,
            params=[
                TransformParamSchema(
                    name=p.name, kind=p.kind, default=p.default,
                    minimum=p.minimum, maximum=p.maximum,
                    label=p.label or p.name, help=p.help,
                )
                for p in t.params
            ],
        )
        for t in TRANSFORMS.values()
    ]


# --------------------------------------------------------------------------- #
# Shared parameter validation                                                  #
# --------------------------------------------------------------------------- #


def _validate_transform(transformation: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Check a transform id and its parameters against the registry."""
    spec = TRANSFORMS.get(transformation)
    if spec is None:
        raise ValueError(
            f"Unknown transformation '{transformation}'. Available: {sorted(TRANSFORMS)}"
        )

    allowed = {p.name for p in spec.params}
    # A typo like `alfa` would otherwise be dropped in silence and the transform
    # would run with its default, which is the worst of both outcomes.
    unknown = set(params) - allowed
    if unknown:
        raise ValueError(
            f"'{transformation}' takes {sorted(allowed) or 'no parameters'}; "
            f"got unexpected {sorted(unknown)}."
        )

    cleaned: Dict[str, Any] = {}
    for p in spec.params:
        if p.name not in params:
            continue
        raw = params[p.name]
        try:
            value = bool(raw) if p.kind == "bool" else (
                int(raw) if p.kind == "int" else float(raw)
            )
        except (TypeError, ValueError):
            raise ValueError(f"'{p.name}' must be a {p.kind}; got {raw!r}.") from None
        if p.minimum is not None and value < p.minimum:
            raise ValueError(
                f"'{p.name}' must be at least {p.minimum} (got {value}). {p.help}".strip()
            )
        if p.maximum is not None and value > p.maximum:
            raise ValueError(
                f"'{p.name}' must be at most {p.maximum} (got {value}). {p.help}".strip()
            )
        cleaned[p.name] = value
    return cleaned


# --------------------------------------------------------------------------- #
# Requests                                                                     #
# --------------------------------------------------------------------------- #


class TransformStep(BaseModel):
    """One link in a transformation chain."""

    transformation: str = Field(..., description="A transform id from GET /transformations.")
    params: Dict[str, Any] = Field(
        default_factory=dict,
        description="Transform parameters. Validated against the transform's declared bounds.",
    )

    @model_validator(mode="after")
    def _check(self) -> "TransformStep":
        self.params = _validate_transform(self.transformation, self.params)
        return self


#: A chain longer than this is almost certainly a mistake, and every step
#: compounds whatever the previous one did to the level and the units.
MAX_CHAIN_LENGTH = 5


def _normalise_chain(
    steps: Optional[List[TransformStep]],
    transformation: Optional[str],
    params: Optional[Dict[str, Any]],
    *,
    what: str,
) -> List[TransformStep]:
    """Accept either the chain form or the single-transform form.

    The single form (`transformation` + `params`) is kept because it is the
    shape every existing client, Bruno request and stored config already sends;
    it is exactly a chain of length one.
    """
    if steps:
        if transformation is not None:
            raise ValueError(
                "Pass either 'steps' or 'transformation', not both — "
                "a single transformation is just a chain of length one."
            )
        if len(steps) > MAX_CHAIN_LENGTH:
            raise ValueError(
                f"A chain may have at most {MAX_CHAIN_LENGTH} steps; got {len(steps)}. "
                "Each step compounds the last, and beyond this the result is not "
                "interpretable."
            )
        return steps
    if transformation is None:
        raise ValueError(f"{what} needs either 'steps' or 'transformation'.")
    return [TransformStep(transformation=transformation, params=params or {})]


class EnrichmentSpec(BaseModel):
    """One derived-channel instruction.

    Either a single `transformation` (+ `params`), or `steps` — an ordered chain
    applied left to right, where each step consumes the previous step's output.
    The chain is stored whole on the channel, so its lineage stays readable.
    """

    source_channel_id: str = Field(
        ..., description="ObjectId of the source channel to transform."
    )
    derived_name: str = Field(
        ..., min_length=1, max_length=120,
        description="Name for the new derived channel (must be unique in the dataset).",
    )
    metric_type: str = Field(
        default="spend", description="Which metric of the source channel to transform."
    )

    #: Chain form.
    steps: List[TransformStep] = Field(
        default_factory=list,
        description="Ordered transformations, each applied to the previous one's output.",
    )
    #: Single form, kept for every existing caller. Mutually exclusive with `steps`.
    transformation: Optional[str] = None
    params: Optional[Dict[str, Any]] = None

    @model_validator(mode="after")
    def _check(self) -> "EnrichmentSpec":
        self.derived_name = self.derived_name.strip()
        if not self.derived_name:
            raise ValueError("derived_name cannot be blank.")
        self.steps = _normalise_chain(
            self.steps, self.transformation, self.params, what="An enrichment",
        )
        # Collapse to the canonical form so downstream code reads `steps` only.
        self.transformation = None
        self.params = None
        return self


class EnrichRequest(BaseModel):
    """Payload for POST /datasets/{id}/enrich."""

    enrichments: List[EnrichmentSpec] = Field(
        ..., min_length=1, description="One or more derived channels to add."
    )

    @model_validator(mode="after")
    def _names_unique_within_the_batch(self) -> "EnrichRequest":
        # Two enrichments naming the same channel would otherwise fail halfway
        # through, leaving the earlier ones committed.
        seen: Dict[str, str] = {}
        for e in self.enrichments:
            key = e.derived_name.casefold()
            if key in seen:
                raise ValueError(
                    f"Two enrichments are both named {e.derived_name!r}."
                )
            seen[key] = e.derived_name
        return self


class TransformPreviewRequest(BaseModel):
    """Payload for POST /datasets/{id}/transform/preview — reads, writes nothing."""

    source_channel_id: str
    metric_type: str = "spend"

    steps: List[TransformStep] = Field(default_factory=list)
    transformation: Optional[str] = None
    params: Optional[Dict[str, Any]] = None

    @model_validator(mode="after")
    def _check(self) -> "TransformPreviewRequest":
        self.steps = _normalise_chain(
            self.steps, self.transformation, self.params, what="A preview",
        )
        self.transformation = None
        self.params = None
        return self


# --------------------------------------------------------------------------- #
# Preview response                                                             #
# --------------------------------------------------------------------------- #


class TransformPreview(BaseModel):
    """What a transform would do, before anything is created."""

    model_config = ConfigDict(protected_namespaces=())

    dates: List[str]
    source_values: List[float]
    transformed_values: List[float]

    source_total: float
    transformed_total: float
    #: transformed / source. 1.0 means the level is preserved.
    total_ratio: Optional[float] = None

    #: Measured, not assumed. The registry states only what is provable; whether
    #: a given transform is too close to its own source depends on the data, so
    #: it is computed here and shown to the user.
    correlation_with_source: Optional[float] = None

    #: For a chain, the **worst** classification among its steps: a chain is only
    #: as safe as its least safe link, and one adstock in the middle makes the
    #: whole thing duplicate what the model fits.
    model_fit: str
    model_fit_reason: str
    use_instead: Optional[str] = None
    #: Data-dependent notes — e.g. a correlation high enough to be a problem.
    notes: List[str] = Field(default_factory=list)
    #: The chain that produced this, in order — `["lag(periods=2)", "moving_avg(window=4)"]`.
    steps_applied: List[str] = Field(default_factory=list)
