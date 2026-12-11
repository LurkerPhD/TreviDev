"""Python LanguageAdapter for the contents of an Immutable Candidate Snapshot."""
from __future__ import annotations

import builtins
import hashlib
import json
import sys
import tokenize
from dataclasses import fields

from trevidev.contracts.models import ObservationIR, ObservedEdge, ObservedSymbol, Provenance
from trevidev.adapters import FactCache
from .python_facts import Call, FACTS_FORMAT, FileFacts, ImportSite, parse_file
from .python_index import SnapshotIndex, module_name


VERSION = f"7.cpython-{sys.version_info.major}.{sys.version_info.minor}"


def _checksum(key: str, payload: str) -> str:
    return hashlib.sha256((key + "\0" + payload).encode()).hexdigest()


def _decode_cache(key: str, value: str) -> FileFacts | None:
    digest, separator, payload = value.partition("\n")
    if not separator or digest != _checksum(key, payload):
        return None
    try:
        record = json.loads(payload)
        if not isinstance(record, dict) or set(record) != {f.name for f in fields(FileFacts)}:
            return None
        return FACTS_FORMAT.validate_python(record)
    except (ValueError, TypeError, RecursionError):
        return None


def _read_facts(raw: bytes, digest: str, cache: FactCache | None) -> FileFacts:
    key = f"python-ast/{VERSION}/{digest}"
    if cache is not None:
        value = cache.cache_get(key)
        if isinstance(value, str) and value:
            stored = _decode_cache(key, value)
            if stored is not None:
                return stored
    facts = parse_file(raw)
    if cache is not None:
        payload = FACTS_FORMAT.dump_json(facts).decode("utf-8")
        cache.cache_put(key, _checksum(key, payload) + "\n" + payload)
    return facts


from collections.abc import Iterator
from trevidev.contracts.vocabulary import Completeness, RelationModality, Soundness


def _soundness(mode: RelationModality, located: bool) -> Soundness:
    return "sound" if located and mode == "must" else "unsound"


def _completeness(mode: RelationModality, located: bool) -> Completeness:
    return "complete" if located and mode == "must" else "partial"


def _imports(index: SnapshotIndex, mod: str, site: ImportSite, prov: Provenance) -> Iterator[ObservedEdge]:
    base, full, file = index.import_target(mod, site)
    source = (mod + "." + site.scope) if site.scope else mod
    mode: RelationModality = "must" if site.direct and base and site.name != "*" else "may"
    yield ObservedEdge(
        file=index.modules[mod], line=site.line, source_symbol=source, kind="import",
        target_symbol=full or None, target_file=file, analysis_method="static_semantic",
        relation_modality=mode, soundness=_soundness(mode, bool(file)),
        completeness=_completeness(mode, bool(file)), provenance=prov,
    )
    # A facade contributes the physical import edge AND the resolved dependency
    # on its implementing symbol when these reach different files.
    binding = index.follow(full)
    owner = index.owners.get(binding.name)
    resolved_file = index.modules.get(owner) if owner is not None else None
    if resolved_file and resolved_file != file:
        yield ObservedEdge(
            file=index.modules[mod], line=site.line, source_symbol=source, kind="import",
            target_file=resolved_file, target_symbol=binding.name, is_reexport=True,
            analysis_method="static_semantic", relation_modality="may",
            soundness="unsound", completeness="partial", provenance=prov,
        )


def _public_imports(index: SnapshotIndex, mod: str, file: str, facts: FileFacts,
                    names: list[str], report: ObservationIR, prov: Provenance) -> None:
    for site in facts.imports:
        report.edges.extend(_imports(index, mod, site, prov))
        alias = site.alias or site.name
        if site.scope or alias not in names or (facts.exports is None and not file.endswith("__init__.py")):
            continue
        bound = index.lookup(mod, "", alias)
        definition = index.definitions.get(bound.name)
        if definition and site.direct:
            mode: RelationModality = "must" if bound.certain else "may"
            report.symbols.append(ObservedSymbol(
                file=file, line=site.line, symbol_identity=mod + "." + alias,
                signature=definition.signature, fields=definition.fields,
                analysis_method="static_semantic", relation_modality=mode,
                soundness=_soundness(mode, True), completeness=_completeness(mode, True), provenance=prov,
            ))


def _unlocated(index: SnapshotIndex, mod: str, site: Call) -> str:
    chain = site.chain
    facts = index.facts[index.modules[mod]]
    if not chain or "()" in chain or "*" in facts.bindings:
        return "Target undetermined"
    root = chain[0]
    count = facts.bindings.get(root, 0)
    if not count and len(chain) == 1 and root in dir(builtins):
        return "Builtin name"
    alias = index.aliases.get((mod, "", root))
    if count != 1 or not alias or not alias.certain:
        return "Target undetermined"
    package = alias.name.partition(".")[0]
    if package in index.project_roots:
        return "Target undetermined"
    if package in sys.stdlib_module_names:
        return "Standard library import"
    return "Absolute import outside index"


def _call(index: SnapshotIndex, mod: str, file: str, call: Call, prov: Provenance) -> ObservedEdge | None:
    binding = index.call_target(mod, call)
    if not binding.name and index.is_noise_call(mod, call):
        return None
    owner = index.owners.get(binding.name)
    mode: RelationModality = ("must" if binding.certain else "may") if binding.name else "unknown"
    source = mod + "." + call.scope if call.scope else mod
    located = bool(owner)
    return ObservedEdge(
        file=file, line=call.line, source_symbol=source,
        target_file=index.modules.get(owner) if owner is not None else None,
        target_symbol=binding.name or None, kind="call", analysis_method="static_semantic",
        relation_modality=mode, soundness=_soundness(mode, located),
        completeness=_completeness(mode, located), provenance=prov,
        call_expression=(call.expression or None) if not owner else None,
        resolution_note=_unlocated(index, mod, call) if not owner else None,
    )


def _project(index: SnapshotIndex, mod: str, facts: FileFacts, report: ObservationIR, prov: Provenance) -> None:
    file = index.modules[mod]
    names = index.public_names(mod, facts)
    report.exports[file] = names
    if facts.exports is not None:
        report.explicit_exports.append(file)
    for definition in facts.definitions:
        symbol = mod + "." + definition.name
        mode: RelationModality = "may" if symbol in index.ambiguous else "must"
        report.symbols.append(ObservedSymbol(
            file=file, line=definition.line, symbol_identity=symbol,
            signature=definition.signature, fields=definition.fields, design_id=definition.anchor,
            analysis_method="static_semantic", relation_modality=mode,
            soundness=_soundness(mode, True), completeness=_completeness(mode, True), provenance=prov,
        ))
    _public_imports(index, mod, file, facts, names, report, prov)
    report.edges.extend(edge for site in facts.calls if (edge := _call(index, mod, file, site, prov)) is not None)


def observe(snapshot_identity: str, files: dict[str, bytes], cache: FactCache | None = None) -> ObservationIR:
    """Read blob bytes only. Cached facts contain no module or snapshot identities."""
    hashes = {path: hashlib.sha256(raw).hexdigest() for path, raw in sorted(files.items())}
    pyfiles = [path for path in hashes if path.endswith(".py")]
    report = ObservationIR(
        snapshot_identity=snapshot_identity,
        files=pyfiles,
        file_hashes=hashes,
        file_languages={path: "python" for path in pyfiles},
    )
    config = hashlib.sha256(b"source-roots=.,src;profiles=explicit-imports,nominal-types")
    if "pyproject.toml" in files:
        config.update(files["pyproject.toml"])
    prov = Provenance(analyzer="trevidev.python.ast", version=VERSION, snapshot_identity=snapshot_identity,
                      config_hash=config.hexdigest())
    parsed = {}
    for path in pyfiles:
        try:
            parsed[path] = _read_facts(files[path], hashes[path], cache)
        except (SyntaxError, UnicodeError, tokenize.TokenError, RecursionError, ValueError) as exc:
            report.errors[path] = str(exc)
    index = SnapshotIndex(parsed)
    for path, facts in parsed.items():
        mod = module_name(path, index.strip_src)
        if mod not in index.modules:
            report.errors[path] = f"ambiguous import root for {mod}"
            continue
        if facts.errors:
            report.errors[path] = "\n".join(facts.errors)
        _project(index, mod, facts, report, prov)
    report.errors.update(index.anchor_errors())
    return ObservationIR.model_validate(report.model_dump())
