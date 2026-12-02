"""Match declared boundaries and public symbols without guessing identity."""

from collections import defaultdict
from dataclasses import dataclass, field

from adh.contracts.models import (
    ContractGraph, DataType, GuardrailFinding, Module, ObservationIR, ObservedSymbol, PublicInterface,
)
from adh.contracts.ownership import effective_status, owner


def diagnostic(rule: str, hard: bool, file: str, line: int, message: str, fix: str) -> dict:
    return GuardrailFinding(rule_id=rule, severity="hard_block" if hard else "visual_warning",
                            file=file, line=line, message=message, suggested_fix=fix).model_dump(mode="json")


@dataclass(frozen=True)
class Match:
    verdict: str
    reason: str
    file: str
    line: int = 1

    def row(self, key: str, module: str, required: bool) -> dict:
        return {"design_id": key, "module": module, "verdict": self.verdict, "file": self.file,
                "line": self.line, "reason": self.reason, "required": required}


@dataclass
class SymbolIndex:
    names: dict[str, list[ObservedSymbol]] = field(default_factory=lambda: defaultdict(list))
    anchors: dict[str, list[ObservedSymbol]] = field(default_factory=lambda: defaultdict(list))
    local: dict[tuple[str, str], list[ObservedSymbol]] = field(default_factory=lambda: defaultdict(list))

    @classmethod
    def build(cls, ir: ObservationIR) -> "SymbolIndex":
        index = cls()
        for symbol in ir.symbols:
            index.names[symbol.symbol_identity].append(symbol)
            if symbol.compiler_identity:
                index.names[symbol.compiler_identity].append(symbol)
            index.local[symbol.file, symbol.symbol_identity.rsplit(".", 1)[-1]].append(symbol)
            if symbol.design_id:
                index.anchors[symbol.design_id].append(symbol)
        return index


def _files(module: Module) -> set[str]:
    return {member.partition("::")[0] for member in module.members}


def _boundary(module: Module, files: set[str], ir: ObservationIR, index: SymbolIndex, parents: set) -> Match:
    wanted = _files(module)
    location = min(wanted, default=".adh/contracts.yaml")
    failures = wanted & ir.errors.keys()
    if failures:
        file = min(failures)
        return Match("UNKNOWN", ir.errors[file], file)
    if missing := wanted - files:
        return Match("MISSING", "Declared member file is absent", min(missing))
    if not wanted and module.design_id not in parents:
        return Match("MISSING", "The leaf module has no materialized member", location)
    for member in module.members:
        file, sep, anchor = member.partition("::")
        if sep and not any(s.file == file for s in index.names.get(anchor, [])):
            return Match("MISSING", f"Missing symbol member {anchor}", file)
    return Match("MATCHED", "Declared member boundaries are present", location)


def _semantic(symbol: ObservedSymbol) -> bool:
    return symbol.analysis_method == "static_semantic" and symbol.soundness == "sound"


def _shape(item: DataType | PublicInterface, symbol: ObservedSymbol, graph: ContractGraph, module: Module) -> Match:
    location = symbol.file, symbol.line
    if not _semantic(symbol):
        return Match("UNKNOWN", "Insufficient semantic evidence for this identity", *location)
    if owner(graph, symbol.file, symbol.symbol_identity) != module:
        return Match("MISMATCHED", "Declaration is outside its logical module members", *location)
    if isinstance(item, DataType) and item.fields != symbol.fields:
        return Match("MISMATCHED", "Observed data fields differ from the declared fields", *location)
    if isinstance(item, PublicInterface) and item.signature != symbol.signature:
        return Match("MISMATCHED", "Observed signature differs from the declared signature", *location)
    return Match("MATCHED", "Declared identity and shape agree", *location)


def _lookup(item: DataType | PublicInterface, module: Module, graph: ContractGraph, index: SymbolIndex) -> list:
    if item.qualified_name:
        matches = index.names.get(item.qualified_name, [])
        if (module.language == "cpp" and isinstance(item, PublicInterface) and len(matches) > 1):
            exact = [s for s in matches if s.signature == item.signature]
            if len(exact) == 1:
                return exact
        return matches
    label = item.name if isinstance(item, DataType) else item.design_id
    return [s for file in _files(module) for s in index.local.get((file, label), [])
            if owner(graph, file, s.symbol_identity) == module]


def _symbol(item: DataType | PublicInterface, module: Module, graph: ContractGraph, ir: ObservationIR,
            index: SymbolIndex) -> Match:
    name = item.qualified_name or (item.name if isinstance(item, DataType) else item.design_id)
    files = _files(module)
    file = min(files, default=".adh/contracts.yaml")
    candidates = _lookup(item, module, graph, index)
    anchors = index.anchors.get(item.design_id, [])
    if len(candidates) > 1 or len(anchors) > 1:
        return Match("UNKNOWN", "Multiple source declarations or anchors have this identity", file)
    if candidates:
        if anchors and anchors[0] != candidates[0]:
            return Match("UNKNOWN", "Identity and design anchor point to different declarations", file)
        return _shape(item, candidates[0], graph, module)
    if anchors and _semantic(anchors[0]):
        s = anchors[0]
        return Match("CANDIDATE_REMAP", f"Confirm the unique anchor at {s.symbol_identity}", s.file, s.line)
    return _fallback_match(item, name, file, files, ir)


def _fallback_match(item: DataType | PublicInterface, name: str, file: str,
                    files: set[str], ir: ObservationIR) -> Match:
    if isinstance(item, DataType) and item.kind == "alias" and any(item.name in ir.exports.get(f, []) for f in files):
        return Match("MATCHED", f"Declared alias {item.name} is exported", file)
    if files & ir.errors.keys():
        return Match("UNKNOWN", "A member could not be analyzed", file)
    return Match("MISSING", f"Declared symbol {name} was not observed", file)


def _exports(graph: ContractGraph, ir: ObservationIR, index: SymbolIndex, declared: dict) -> list[dict]:
    records = []
    facades = set(ir.explicit_exports)
    bindings = {(e.file, e.target_symbol) for e in ir.edges if e.file in facades and e.kind == "import"}
    for file in sorted(facades):
        for name in sorted(ir.exports.get(file, [])):
            symbols = index.local.get((file, name), [])
            symbol = symbols[0] if len(symbols) == 1 else None
            module = owner(graph, file, symbol.symbol_identity if symbol else None)
            if module and module.governance_coverage == "required_upfront":
                row = _public_export(file, name, symbol, module, declared[module.design_id], bindings)
                if row:
                    records.append(row)
    return records


def _public_export(file: str, name: str, symbol: ObservedSymbol | None, module: Module,
                   declarations: set[str], bindings: set) -> dict | None:
    if symbol and symbol.symbol_identity in declarations:
        return None
    for identity in declarations:
        if identity.rsplit(".", 1)[-1] == name and ((file, identity) in bindings or "." not in identity):
            return None
    match = Match("EXTRA", f"Undeclared public export {name}", file, symbol.line if symbol else 1)
    return match.row(f"{file}::{name}", module.design_id, False)


def _findings(records: list[dict], pinned: set[str]) -> list[dict]:
    findings = []
    for row in records:
        verdict = row["verdict"]
        if verdict == "MATCHED" or (verdict == "MISSING" and not row["required"]):
            continue
        key = row["module"] if verdict == "EXTRA" else row["design_id"]
        hard = key in pinned and verdict in {"MISSING", "MISMATCHED", "EXTRA"}
        findings.append(diagnostic(f"contract.{verdict.lower()}", hard, row["file"], row["line"],
                                   row["reason"], "Align the implementation with the declared member or interface, or submit a contract delta."))
    return findings


def reconcile(graph: ContractGraph, ir: ObservationIR) -> tuple[list[dict], list[dict]]:
    modules = {m.design_id: m for m in graph.modules}
    index, files = SymbolIndex.build(ir), set(ir.files)
    parents = {m.parent for m in graph.modules}
    records = [_boundary(m, files, ir, index, parents).row(m.design_id, m.design_id, m.governance_coverage == "required_upfront")
               for m in graph.modules]
    declared = defaultdict(set)
    for item in [*graph.interfaces, *graph.data_types]:
        declared[item.module].add(item.qualified_name or item.name)
        match = _symbol(item, modules[item.module], graph, ir, index)
        records.append(match.row(item.design_id, item.module, item.governance_coverage == "required_upfront"))
    records += _exports(graph, ir, index, declared)
    pinned = {item.design_id for item in [*graph.modules, *graph.interfaces, *graph.data_types]
              if effective_status(graph, item) == "pinned"}
    return records, _findings(records, pinned)
