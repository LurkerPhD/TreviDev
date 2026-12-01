"""Data exchanged by the pure kernel and its adapters."""
from __future__ import annotations

import ast
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from adh.contracts.vocabulary import (
    AnalysisMethod, ChangeAuthority, Completeness, ContractOrigin, EffectPurity,
    GovernanceCoverage, GuardrailSeverity, ModuleRole, MutationLock,
    ObservationKind, OnboardingTier, RelationKind, RelationModality, Soundness,
)


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def relative_path(value: str) -> str:
    parts = value.rstrip("/").split("/")
    if not value or "\\" in value or ":" in value or any(p in {"", ".", ".."} for p in parts):
        raise ValueError(f"expected repository-relative POSIX path: {value!r}")
    return value


class Managed(Record):
    design_id: str = Field(min_length=1)
    contract_origin: ContractOrigin = "agent_assumed"
    governance_coverage: GovernanceCoverage = "required_upfront"
    change_authority: ChangeAuthority = "planner_approval"
    confirmed_by: str | None = None


class Module(Managed):
    name: str = ""
    parent: str | None = None
    members: list[str] = Field(default_factory=list)
    target_path: str | None = None
    module_role: ModuleRole = "domain"
    effect_purity: EffectPurity = "effectful"
    onboarding_tier: OnboardingTier = "glass_box_strict"
    mutation_lock: MutationLock = "unlocked"
    lane: str = "Domain"

    @field_validator("members")
    @classmethod
    def validate_members(cls, members: list[str]) -> list[str]:
        for member in members:
            path, sep, anchor = member.partition("::")
            relative_path(path)
            if path.endswith("/") or (sep and not all(x.isidentifier() for x in anchor.split("."))):
                raise ValueError(f"expected exact file or qualified symbol: {member}")
        return members

    @field_validator("target_path")
    @classmethod
    def validate_target(cls, target: str | None) -> str | None:
        return relative_path(target) if target is not None else None


class PublicInterface(Managed):
    module: str
    qualified_name: str
    signature: str

    @field_validator("signature")
    @classmethod
    def canonical_signature(cls, signature: str) -> str:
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


class DataType(Managed):
    module: str
    name: str
    qualified_name: str | None = None
    kind: str = "class"
    fields: dict[str, str] = Field(default_factory=dict)


class Relation(Record):
    source: str = Field(alias="from")
    target: str = Field(alias="to")
    kind: RelationKind = "depends_on"
    payload_types: list[str] = Field(default_factory=list)
    rationale: str = ""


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


class ContractGraph(Record):
    schema_version: str = "2.0"
    baseline_ref: str = "main"
    spec_revision: int = Field(default=0, ge=0)
    modules: list[Module] = Field(default_factory=list)
    interfaces: list[PublicInterface] = Field(default_factory=list)
    data_types: list[DataType] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_references(self) -> ContractGraph:
        items = [*self.modules, *self.interfaces, *self.data_types]
        unique([m.design_id for m in items], "design_id")
        unique([p for m in self.modules for p in m.members], "member assignment")
        validate_parents(self.modules)
        modules = {m.design_id for m in self.modules}
        types = {t.design_id for t in self.data_types}
        if any(t.module not in modules for t in [*self.interfaces, *self.data_types]):
            raise ValueError("unknown owning module")
        for r in self.relations:
            if not {r.source, r.target} <= modules or not set(r.payload_types) <= types:
                raise ValueError(f"unknown relation endpoint or payload type: {r}")
        return self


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

    @property
    def is_certain(self) -> bool:
        return (self.relation_modality == "must" and self.soundness == "sound"
                and self.analysis_method == "static_semantic")


class ObservedSymbol(Observation):
    symbol_identity: str
    signature: str | None = None
    design_id: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)


class ObservationIR(Record):
    snapshot_identity: str
    files: list[str] = Field(default_factory=list)
    file_hashes: dict[str, str] = Field(default_factory=dict)
    symbols: list[ObservedSymbol] = Field(default_factory=list)
    edges: list[ObservedEdge] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)
    exports: dict[str, list[str]] = Field(default_factory=dict)
    explicit_exports: list[str] = Field(default_factory=list)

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
    max_changed_modules: int = Field(default=12, ge=1)
    max_deleted_lines: int = Field(default=400, ge=0)
    max_file_lines: int = Field(default=350, ge=1)
    max_function_complexity: int = Field(default=12, ge=1)
