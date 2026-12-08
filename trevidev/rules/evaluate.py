"""Compare candidate bytes to baseline bytes; all rule inputs are explicit."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from trevidev.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, Module, ObservationIR
from trevidev.contracts.ownership import owner
from trevidev.rules.boundaries import anchor_locks, changed_locks, declarations, dependencies, local_roots
from trevidev.rules.python_policy import (
    added_lines, capability_findings, effect_refs, fail_loud, quota_violations,
    references, strict_typing_violations, suppressions,
)
from trevidev.rules.source import Source, block, matches, parse, test_path, warn
from trevidev.rules.warnings import duplicates, ghost_files, reachable, test_warnings


@dataclass
class Sources:
    parsed: dict[str, Source]
    errors: dict[str, str]


def sources(files: dict[str, bytes], config: GuardrailConfig, reuse: dict[bytes, Source]) -> Sources:
    parsed: dict[str, Source] = {}
    errors: dict[str, str] = {}
    for path, blob in files.items():
        if not path.endswith(".py") or not matches(path, config.scan_paths):
            continue
        try:
            if blob not in reuse:
                reuse[blob] = parse(blob)
            parsed[path] = reuse[blob]
        except (SyntaxError, ValueError, UnicodeError) as error:
            errors[path] = str(error)
    return Sources(parsed, errors)


def blast_radius(graph: ContractGraph, config: GuardrailConfig, before: dict[str, bytes],
                 after: dict[str, bytes], changed: list[str]) -> list[GuardrailFinding]:
    modules = set()
    deleted = 0
    for path in changed:
        if not matches(path, config.scan_paths):
            continue
        module = owner(graph, path)
        modules.add(module.design_id if module else path)
        old, new = before.get(path, b""), after.get(path, b"")
        if b"\x00" not in old and b"\x00" not in new:
            deleted += len(old.splitlines()) - len(new.splitlines())
    result = []
    if len(modules) > config.max_changed_modules:
        result.append(block("blast_radius.modules", changed[0], 1, f"{len(modules)} changed modules/ungrouped files exceed {config.max_changed_modules}.",
                            "Split the candidate into independently reviewable changes."))
    if deleted > config.max_deleted_lines:
        result.append(block("blast_radius.deletions", changed[0], 1, f"{deleted} net deleted lines exceed {config.max_deleted_lines}.",
                            "Split the deletion or request approval for this migration."))
    return result


def cpp_suppression(path: str, before: bytes, after: bytes) -> list[GuardrailFinding]:
    if not path.endswith((".c", ".cc", ".cpp", ".h", ".hpp")):
        return []
    old = before.decode("utf-8", errors="replace").splitlines()
    lines = after.decode("utf-8", errors="replace").splitlines()
    return [block("anti_suppression", path, line, "New NOLINT suppression.", "Fix the flagged code.")
            for line in added_lines(old, lines) if re.search(r"(?:^|\s)//\s*NOLINT\b", lines[line-1])]


def diff_rules(path: str, old: Source | None, new: Source, config: GuardrailConfig) -> list[GuardrailFinding]:
    changes = added_lines(old.lines if old else [], new.lines)
    result = suppressions(path, new, changes) + test_warnings(path, new, changes)
    if matches(path, config.core_paths):
        result.extend(fail_loud(path, new, changes))
    return result


def enforced_by(module: Module, findings: list[GuardrailFinding]) -> list[GuardrailFinding]:
    if module.contract_origin == "human_pinned":
        return findings
    return [f.model_copy(update={"severity": "visual_warning"}) for f in findings]


def module_rules(graph: ContractGraph, config: GuardrailConfig, path: str, old: Source | None, new: Source) -> list[GuardrailFinding]:
    module = owner(graph, path)
    if module is None:
        return []
    if module.onboarding_tier == "glass_box_strict":
        findings = quota_violations(path, new, config)
        if config.strict_typing and not test_path(path):
            findings.extend(strict_typing_violations(path, new))
        return enforced_by(module, findings)
    if old and len(new.lines) > len(old.lines):
        return enforced_by(module, [block("ratchet.file_growth", path, 1, f"Legacy file grew from {len(old.lines)} to {len(new.lines)} lines.",
                                          "Extract a new module or reduce this file to its previous length.")])
    return []


def arcs_from(ir: ObservationIR, certain_only: bool) -> dict[str, set[str]]:
    arcs: dict[str, set[str]] = defaultdict(set)
    for edge in ir.edges:
        if edge.target_file and (edge.is_certain or not certain_only):
            arcs[edge.file].add(edge.target_file)
    return arcs


def purity_targets(owners: dict[str, Module | None], effects: dict[str, list[tuple[int, str]]]) -> set[str]:
    impure = {path for path, hits in effects.items() if hits}
    impure.update(path for path, module in owners.items() if module and module.effect_purity == "effectful" and module.contract_origin == "human_pinned")
    return impure


def indirect_effect(path: str, arcs: dict[str, set[str]], impure: set[str], certain: bool) -> list[GuardrailFinding]:
    targets = sorted((reachable({path}, arcs) - {path}) & impure)
    if not targets:
        return []
    diagnostic = block if certain else warn
    return [diagnostic("purity.dependency", path, 1, f"Pure module has {'a confirmed' if certain else 'a possible'} dependency on {targets[0]}.",
                       "Invert the dependency and pass immutable data into the pure module.")]


def purity(graph: ContractGraph, ir: ObservationIR, current: dict[str, Source]) -> list[GuardrailFinding]:
    result = []
    effects = {path: effect_refs(source) for path, source in current.items()}
    owners = {path: owner(graph, path) for path in ir.files}
    impure = purity_targets(owners, effects)
    certain, visible = arcs_from(ir, True), arcs_from(ir, False)
    for path in current:
        module = owners.get(path)
        if module is None or module.effect_purity != "pure" or module.onboarding_tier != "glass_box_strict":
            continue
        findings = indirect_effect(path, certain, impure, True) or indirect_effect(path, visible, impure, False)
        if effects[path]:
            line, symbol = effects[path][0]
            findings.append(block("purity.effect", path, line, f"Pure module uses {symbol}.",
                                  "Move the operation to an effectful adapter and pass in its result."))
        result.extend(enforced_by(module, findings))
    return result


def evaluate(graph: ContractGraph, config: GuardrailConfig, before: dict[str, bytes], after: dict[str, bytes],
             base_ir: ObservationIR, ir: ObservationIR) -> list[GuardrailFinding]:
    changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
    cache: dict[bytes, Source] = {}
    old = sources(before, config, cache)
    new = sources(after, config, cache)
    declared, result = declarations(config, after)
    local = local_roots(ir.files)
    result.extend(anchor_locks(graph, before, after, old.parsed, new.parsed, base_ir, ir))
    result.extend(blast_radius(graph, config, before, after, changed))
    for path in changed:
        previous, candidate = old.parsed.get(path), new.parsed.get(path)
        result.extend(changed_locks(graph, config, path, before.get(path), after.get(path), previous, candidate))
        if not matches(path, config.scan_paths):
            continue
        if candidate:
            result.extend(diff_rules(path, previous, candidate, config))
        else:
            result.extend(cpp_suppression(path, before.get(path, b""), after.get(path, b"")))
    for path, source in new.parsed.items():
        result.extend(dependencies(path, source, local, declared, config))
        result.extend(capability_findings(config, path, references(source)))
        result.extend(module_rules(graph, config, path, old.parsed.get(path), source))
    for path, error in new.errors.items():
        result.append(block("source.parse", path, 1, error, "Repair the Python syntax or source encoding and rerun the gate."))
    result.extend(purity(graph, ir, new.parsed))
    result.extend(_cpp_facts(graph, ir))
    result.extend(ghost_files(graph, config, ir, set(ir.files) - set(base_ir.files)))
    result.extend(duplicates(graph, old.parsed, new.parsed))
    return sorted(result, key=lambda f: (f.file, f.line, f.rule_id, f.message))

def _cpp_facts(graph: ContractGraph, ir: ObservationIR) -> list[GuardrailFinding]:
    result = []
    for fact in ir.policy_facts:
        module = owner(graph, fact["file"])
        if module is None or module.onboarding_tier != "glass_box_strict":
            continue
        if fact["rule"] == "purity.effect" and module.effect_purity != "pure":
            continue
        finding = block(fact["rule"], fact["file"], fact["line"], "C++20 restricted construct: " + fact["name"],
                        "Use explicit value types and keep side effects in an adapter.")
        result.extend(enforced_by(module, [finding]))
    return result
