"""Server-owned, read-only design preview parts for the intelligent workbench.

The local alpha produces deterministic technical previews. A preview is not
an LLM response, authorization token, saved revision, or execution request.
"""
from hashlib import sha256
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from .families import canonical_config, preserve_options, family, preview

class PartModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

class DesignChange(PartModel):
    path: tuple[str, ...]
    operation: Literal["add", "remove", "replace"]
    before: JsonValue = None
    after: JsonValue = None

class DesignPayload(PartModel):
    candidate: dict[str, JsonValue]
    changes: tuple[DesignChange, ...]
    model_family: str
    task: str
    initialization: str
    dataset_format: Literal["classification", "corpus"]
    dataset_policy: Literal["retain", "detach_required", "required_missing", "optional_fixture"]
    estimated_max_parameters: int = Field(ge=0)
    estimated_max_trainable_parameters: int = Field(ge=0)
    steps: tuple[str, ...]
    limitations: tuple[str, ...]

class DesignPreviewPart(PartModel):
    schema_version: Literal[1] = 1
    kind: Literal["model_design_preview"] = "model_design_preview"
    origin: Literal["deterministic_server"] = "deterministic_server"
    status: Literal["draft"] = "draft"
    evidence: Literal["estimate"] = "estimate"
    project_id: str
    base_revision: int = Field(ge=1)
    proposal_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    payload: DesignPayload
    # Empty by design: this read-only part cannot grant mutation permission.
    allowed_action_ids: tuple[()] = ()

def _diff(before, after, path=()):
    if type(before) is not type(after):
        yield DesignChange(path=path, operation="replace", before=before, after=after)
    elif isinstance(before, dict):
        for key in sorted(before.keys() | after.keys()):
            next_path = (*path, key)
            if key not in before:
                yield DesignChange(path=next_path, operation="add", after=after[key])
            elif key not in after:
                yield DesignChange(path=next_path, operation="remove", before=before[key])
            else:
                yield from _diff(before[key], after[key], next_path)
    elif isinstance(before, list):
        for index in range(max(len(before), len(after))):
            next_path = (*path, str(index))
            if index >= len(before):
                yield DesignChange(path=next_path, operation="add", after=after[index])
            elif index >= len(after):
                yield DesignChange(path=next_path, operation="remove", before=before[index])
            else:
                yield from _diff(before[index], after[index], next_path)
    elif before != after:
        yield DesignChange(path=path, operation="replace", before=before, after=after)

def build_design_part(project_id: str, revision: int, current: dict, candidate: dict) -> DesignPreviewPart:
    prior = {k: v for k, v in current.items() if k != "dataset_id"}
    prior.setdefault("method", "scratch")
    previous = canonical_config(prior)
    proposed = preserve_options(candidate, previous)
    # The existing family implementation is authoritative for all estimates.
    design = preview(proposed)
    spec = design["family"]
    if current.get("dataset_id"):
        policy = "retain" if family(previous)["dataset_format"] == spec["dataset_format"] else "detach_required"
    else:
        policy = "required_missing" if spec["requires_dataset"] else "optional_fixture"
    payload = DesignPayload(
        candidate=design["config"], changes=tuple(_diff(previous, design["config"])),
        model_family=spec["name"], task=spec["task"], initialization=spec["initialization"],
        dataset_format=spec["dataset_format"], dataset_policy=policy,
        estimated_max_parameters=design["estimated_max_parameters"],
        estimated_max_trainable_parameters=design["estimated_max_trainable_parameters"],
        steps=tuple(design["steps"]), limitations=tuple(design["limitations"]) + (
            "Read-only design preview. No revision or training job has been created.",
            "Estimates are upper bounds, not measured parameter counts or runtime quotes.",
        ),
    )
    identity = {"schema_version": 1, "project_id": project_id, "base_revision": revision,
                "payload": payload.model_dump(mode="json")}
    digest = sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False,
                              separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    return DesignPreviewPart(project_id=project_id, base_revision=revision,
                             proposal_digest=digest, payload=payload)
