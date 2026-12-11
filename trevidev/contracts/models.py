"""Data exchanged by the pure kernel and its adapters."""
from __future__ import annotations

import ast
from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator

from trevidev.contracts.vocabulary import (
    AnalysisMethod, ChangeAuthority, Completeness, ContractLanguage, ContractOrigin,
    ContractStatus, EffectPurity, GovernanceCoverage, GuardrailSeverity, ModuleRole,
    MutationLock, ObservationKind, OnboardingTier, RelationKind, RelationModality, Soundness,
)


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def relative_path(value: str) -> str:
    parts = value.rstrip("/").split("/")
    if not value or "\\" in value or ":" in value or any(p in {"", ".", ".."} for p in parts):
        raise ValueError(f"expected repository-relative POSIX path: {value!r}")
    return value


def _python_signature(signature: str) -> str:
    value = signature.strip()
    prefix = "async " if value.startswith("async ") else ""
    try:
        body = ast.parse(f"{prefix}def interface{value.removeprefix(prefix)}:\n    pass").body
    except SyntaxError as error:
        raise ValueError("invalid Python interface signature") from error
    if len(body) != 1 or not isinstance(body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("expected a single Python interface signature")
    fn = body[0]
    if len(fn.body) != 1 or not isinstance(fn.body[0], ast.Pass):
        raise ValueError("expected parameters and return annotation only")
    result = f"{prefix}({ast.unparse(fn.args)})"
    return result + (" -> " + ast.unparse(fn.returns) if fn.returns else "")


def _inherited_dump(data: dict[str, object]) -> bool:
    """Detect older full dumps that emitted null status and default origin for inherited children."""
    return "module" in data and data.get("status", "") is None and data.get("contract_origin") == "agent_assumed"


def _sync_status_fields(data: dict[str, object], default_status: ContractStatus | None) -> dict[str, object]:
    out = dict(data)
    if _inherited_dump(out):
        out.pop("contract_origin", None)
    status, origin = out.get("status"), out.get("contract_origin")
    if status is None and origin is not None:
        out["status"] = "pinned" if origin == "human_pinned" else "draft"
    elif status is None and default_status is not None:
        out["status"] = default_status
    eff_status = out.get("status")
    if eff_status == "pinned" and origin is None:
        out["contract_origin"] = "human_pinned"
        out.setdefault("change_authority", "human_approval")
    elif eff_status in ("observed", "draft", "pending_delete") and origin is None:
        out["contract_origin"] = "agent_assumed"
    return out


class Managed(Record):
    design_id: str = Field(min_length=1)
    status: ContractStatus | None = None
    contract_origin: ContractOrigin = "agent_assumed"
    governance_coverage: GovernanceCoverage = "required_upfront"
    change_authority: ChangeAuthority = "planner_approval"
    confirmed_by: str | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> object:
        record = handler(self)
        if self.status is None and isinstance(record, dict):
            record.pop("status", None)
            record.pop("contract_origin", None)
        return record

    @model_validator(mode="before")
    @classmethod
    def sync_status(cls, data: object) -> object:
        if isinstance(data, dict):
            default: ContractStatus | None = "draft" if cls is Module else None
            return _sync_status_fields({str(k): v for k, v in data.items()}, default)
        return data


class Module(Managed):
    name: str = ""
    summary: str = ""
    member_summaries: dict[str, str] = Field(default_factory=dict)
    parent: str | None = None
    members: list[str] = Field(default_factory=list)
    exports: list[str] = Field(default_factory=list)
    target_path: str | None = None
    language: ContractLanguage = "python"
    module_role: ModuleRole = "domain"
    effect_purity: EffectPurity = "effectful"
    onboarding_tier: OnboardingTier = "glass_box_strict"
    mutation_lock: MutationLock = "unlocked"
    lane: str = "Domain"
    status: ContractStatus | None = "draft"

    @field_validator("members")
    @classmethod
    def validate_members(cls, members: list[str]) -> list[str]:
        for member in members:
            if "::" in member or member.endswith("/"):
                raise ValueError(f"expected file-level repository-relative path: {member!r}")
            relative_path(member)
        return members

    @field_validator("target_path")
    @classmethod
    def validate_target(cls, target: str | None) -> str | None:
        return relative_path(target) if target is not None else None

    @field_validator("member_summaries")
    @classmethod
    def validate_member_summaries(cls, member_summaries: dict[str, str]) -> dict[str, str]:
        for path in member_summaries:
            relative_path(path)
        return member_summaries


class PublicInterface(Managed):
    module: str
    qualified_name: str
    signature: str
    language: ContractLanguage | None = None

    @field_validator("signature")
    @classmethod
    def validate_signature(cls, signature: str) -> str:
        value = signature.strip()
        if not value or "\n" in value:
            raise ValueError("signature must be a non-empty single line")
        return value


class DataType(Managed):
    module: str
    name: str
    qualified_name: str | None = None
    kind: str = "class"
    fields: dict[str, str] = Field(default_factory=dict)
    language: ContractLanguage | None = None


class Relation(Record):
    source: str = Field(alias="from")
    target: str = Field(alias="to")
    kind: RelationKind = "depends_on"
    payload_types: list[str] = Field(default_factory=list)
    rationale: str = ""


class OracleContract(Managed):
    path: str
    targets: list[str] = Field(default_factory=list)

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        if value.endswith("/"):
            raise ValueError(f"oracle path must be a file: {value!r}")
        return relative_path(value)


def unique(items: list[str], label: str) -> None:
    if len(items) != len(set(items)):
        raise ValueError(f"duplicate {label}")


def validate_parents(modules: list[Module]) -> None:
    parents = {m.design_id: m.parent for m in modules}
    for start in parents:
        node: str | None = start
        chain: set[str] = set()
        while node is not None:
            if node in chain or node not in parents:
                raise ValueError(f"invalid parent chain of {start}: {node}")
            chain.add(node)
            node = parents[node]


def _descendants(root_id: str, children: dict[str, list[str]]) -> set[str]:
    seen = {root_id}
    stack = [root_id]
    while stack:
        cur = stack.pop()
        for child in children.get(cur, []):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return seen


class ContractGraph(Record):
    schema_version: str = "2.1"
    baseline_ref: str = "main"
    spec_revision: int = Field(default=0, ge=0)
    layers: list[str] = Field(default_factory=list)
    modules: list[Module] = Field(default_factory=list)
    interfaces: list[PublicInterface] = Field(default_factory=list)
    data_types: list[DataType] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    oracles: list[OracleContract] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_references(self) -> ContractGraph:
        items = [*self.modules, *self.interfaces, *self.data_types, *self.oracles]
        unique([m.design_id for m in items], "design_id")
        unique([p for m in self.modules for p in m.members], "member assignment")
        validate_parents(self.modules)
        mod_map = {m.design_id: m for m in self.modules}
        self._check_containers_and_owners(mod_map)
        self._normalize_python_signatures(mod_map)
        self._check_exports(mod_map)
        self._check_relations_and_oracles(mod_map)
        return self

    def _check_containers_and_owners(self, mod_map: dict[str, Module]) -> None:
        containers = {m.parent for m in self.modules if m.parent is not None}
        for cid in containers:
            if mod_map[cid].members:
                raise ValueError(f"pure container {cid!r} must not hold direct file members")
        if any(t.module not in mod_map for t in [*self.interfaces, *self.data_types]):
            raise ValueError("unknown owning module")

    def _normalize_python_signatures(self, mod_map: dict[str, Module]) -> None:
        for iface in self.interfaces:
            if (iface.language or mod_map[iface.module].language) == "python":
                iface.signature = _python_signature(iface.signature)

    def _check_exports(self, mod_map: dict[str, Module]) -> None:
        exports_owner = {item.design_id: item.module for item in [*self.interfaces, *self.data_types]}
        children: dict[str, list[str]] = {}
        for m in self.modules:
            if m.parent is not None:
                children.setdefault(m.parent, []).append(m.design_id)
        for m in self.modules:
            allowed = _descendants(m.design_id, children) if m.exports else set()
            for eid in m.exports:
                if eid not in exports_owner or exports_owner[eid] not in allowed:
                    raise ValueError(f"export {eid!r} does not belong to {m.design_id!r}")

    def _check_relations_and_oracles(self, mod_map: dict[str, Module]) -> None:
        types = {t.design_id for t in self.data_types}
        for r in self.relations:
            if not {r.source, r.target} <= mod_map.keys() or not set(r.payload_types) <= types:
                raise ValueError(f"unknown relation endpoint or payload type: {r}")
        for o in self.oracles:
            if not set(o.targets) <= mod_map.keys():
                raise ValueError(f"unknown oracle target in {o.design_id!r}")
        if self.layers:
            unique(self.layers, "layer")
            layer_set = set(self.layers)
            for m in self.modules:
                if m.lane not in layer_set:
                    raise ValueError(f"module {m.design_id!r} lane {m.lane!r} is not in layers")


class Provenance(Record):
    analyzer: str
    version: str
    snapshot_identity: str
    config_hash: str


class Observation(Record):
    file: str
    line: int = Field(ge=1)
    analysis_method: AnalysisMethod
    relation_modality: RelationModality
    soundness: Soundness
    completeness: Completeness
    provenance: Provenance


class ObservedEdge(Observation):
    is_reexport: bool = False
    source_symbol: str = ""
    target_file: str | None = None
    target_symbol: str | None = None
    kind: ObservationKind
    call_expression: str | None = None
    resolution_note: str | None = None

    @property
    def is_certain(self) -> bool:
        return (self.relation_modality == "must" and self.soundness == "sound"
                and self.analysis_method == "static_semantic")


class ObservedSymbol(Observation):
    compiler_identity: str | None = None
    symbol_identity: str
    signature: str | None = None
    design_id: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)


class ObservationIR(Record):
    snapshot_identity: str
    files: list[str] = Field(default_factory=list)
    file_hashes: dict[str, str] = Field(default_factory=dict)
    file_languages: dict[str, str] = Field(default_factory=dict)
    linkable_languages: list[str] = Field(default_factory=list)
    symbols: list[ObservedSymbol] = Field(default_factory=list)
    edges: list[ObservedEdge] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)
    exports: dict[str, list[str]] = Field(default_factory=dict)
    explicit_exports: list[str] = Field(default_factory=list)
    policy_facts: list[dict] = Field(default_factory=list)
    native_symbols: dict[str, dict[str, str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_snapshot_identity(self) -> ObservationIR:
        for record in [*self.edges, *self.symbols]:
            if record.provenance.snapshot_identity != self.snapshot_identity:
                raise ValueError(f"observation from another snapshot: {record.file}:{record.line}")
        return self


class GuardrailFinding(Record):
    rule_id: str
    severity: GuardrailSeverity
    file: str
    line: int = Field(default=1, ge=1)
    message: str
    suggested_fix: str


class GuardrailConfig(Record):
    path_locks: dict[str, MutationLock] = Field(default_factory=dict)
    capability_whitelist: dict[str, list[str]] = Field(default_factory=dict)
    manifest_paths: list[str] = ["pyproject.toml", "requirements*.txt", "CMakeLists.txt"]
    import_packages: dict[str, str] = {"yaml": "PyYAML"}
    extra_dependencies: list[str] = Field(default_factory=list)
    core_paths: list[str] = ["*.py"]
    entry_points: list[str] = Field(default_factory=list)
    scan_paths: list[str] = ["*"]
    languages: list[ContractLanguage] = Field(default_factory=list)
    max_changed_modules: int = Field(default=12, ge=1)
    max_deleted_lines: int = Field(default=400, ge=0)
    max_file_lines: int = Field(default=350, ge=1)
    max_function_complexity: int = Field(default=12, ge=1)
    strict_typing: bool = False
