"""Bind per-file facts against exactly one snapshot's module table."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from importlib.util import resolve_name
from pathlib import PurePosixPath

from .python_facts import Call, Definition, FileFacts, ImportSite


def module_name(file: str, strip_src: bool = True) -> str:
    parts = list(PurePosixPath(file).with_suffix("").parts)
    if strip_src and parts[:1] == ["src"] and file != "src/__init__.py":
        parts = parts[1:]
    if parts[-1:] == ["__init__"]:
        parts.pop()
    return ".".join(parts)


@dataclass(frozen=True)
class Binding:
    name: str
    certain: bool


class SnapshotIndex:
    def __init__(self, files: dict[str, FileFacts]):
        self.modules: dict[str, str] = {}
        self.definitions: dict[str, Definition] = {}
        self.aliases: dict[tuple[str, str, str], Binding] = {}
        self.owners: dict[str, str] = {}
        self.ambiguous: set[str] = set()
        self.facts = files
        self.strip_src = "src/__init__.py" not in files
        for file in files:
            mod = module_name(file, self.strip_src)
            if mod in self.modules:
                self.ambiguous.add(mod)
            self.modules[mod] = file
        for mod in self.ambiguous:
            del self.modules[mod]
        self.project_roots = {mod.partition(".")[0] for mod in (*self.modules, *self.ambiguous)}
        for mod, file in self.modules.items():
            self._register(mod, files[file])

    def _register(self, mod: str, facts: FileFacts) -> None:
        for d in facts.definitions:
            symbol = mod + "." + d.name
            self.owners[symbol] = mod
            if symbol in self.definitions:
                self.ambiguous.add(symbol)
            self.definitions[symbol] = d
        for site in facts.imports:
            base, full, _ = self.import_target(mod, site)
            local = site.alias or site.name.split(".")[0]
            symbol = full if site.base is not None or site.alias else local
            key = (mod, site.scope, local)
            if not base or (key in self.aliases and self.aliases[key].name != symbol):
                self.aliases[key] = Binding("", False)
            elif key not in self.aliases:
                self.aliases[key] = Binding(symbol, site.direct)
        for name in facts.assignments:
            self.owners[mod + "." + name] = mod
            self.aliases.pop((mod, "", name), None)

    def import_target(self, mod: str, site: ImportSite):
        """Return import owner, textual entity, and directly referenced file."""
        if site.base is None:
            return site.name, site.name, self.modules.get(site.name)
        package = mod if self.modules[mod].endswith("__init__.py") else mod.rpartition(".")[0]
        try:
            base = resolve_name("." * site.level + site.base, package)
        except (ValueError, ImportError):
            return "", site.name, None
        full = base + "." + site.name
        return base, full, self.modules.get(full) or self.modules.get(base)

    def follow(self, name: str, certain: bool = True) -> Binding:
        """Follow only re-exports with concrete, non-conflicting bindings."""
        used_exports: set[tuple[str, str]] = set()
        while name:
            if name in self.ambiguous:
                break
            if name in self.definitions or name in self.modules or name in self.owners:
                return Binding(name, certain)
            parts = name.split(".")
            for split in range(len(parts)-1, 0, -1):
                owner, ident = ".".join(parts[:split]), parts[split]
                mapped = self.aliases.get((owner, "", ident))
                if mapped:
                    # Cyclic re-exports can grow the suffix on each expansion.
                    # Each export binding may be traversed only once per lookup.
                    export = (owner, ident)
                    if export in used_exports:
                        return Binding("", False)
                    used_exports.add(export)
                    name = ".".join([mapped.name, *parts[split+1:]]) if mapped.name else ""
                    certain = certain and mapped.certain
                    break
            else:
                break
        return Binding("", False)

    def lookup(self, mod: str, scope: str, name: str) -> Binding:
        # A value parameter may shadow an import in the same module.
        file = self.facts[self.modules[mod]]
        parts = scope.split(".") if scope else []
        for depth in range(len(parts), -1, -1):
            parent = ".".join(parts[:depth])
            locals_ = file.locals.get(parent, {})
            if name in locals_:
                hint = locals_[name]
                if hint.startswith("@"):
                    return self.follow(mod + "." + hint[1:], False)
                return self.type_hint(mod, hint)
            alias = self.aliases.get((mod, parent, name))
            if alias:
                return self.follow(alias.name, alias.certain)
            qualified = ".".join(filter(None, (mod, parent, name)))
            if qualified in self.definitions:
                return self.follow(qualified)
        return Binding("", False)

    def type_hint(self, mod: str, hint: str) -> Binding:
        if not hint:
            return Binding("", False)
        first, _, tail = hint.partition(".")
        alias = self.aliases.get((mod, "", first))
        base = alias.name if alias else mod + "." + first
        name = base + "." + tail if tail else base
        return self.follow(name, False)

    def call_target(self, mod: str, site: Call) -> Binding:
        if not site.chain:
            return Binding("", False)
        binding = self.lookup(mod, site.scope, site.chain[0])
        for token in site.chain[1:]:
            definition = self.definitions.get(binding.name)
            if token == "()":
                if definition is None:
                    return Binding("", False)
                if definition.is_class:
                    binding = Binding(binding.name, False)
                else:
                    binding = self.type_hint(self.owners[binding.name], definition.returns)
            elif definition and token in definition.fields:
                binding = self.type_hint(self.owners[binding.name], definition.fields[token])
            else:
                binding = self.follow(binding.name + "." + token, binding.certain)
            if not binding.name:
                break
        definition = self.definitions.get(binding.name)
        if definition is None:
            return Binding("", False)
        return Binding(binding.name, binding.certain and not definition.decorated)

    def public_names(self, mod: str, facts: FileFacts) -> list[str]:
        if facts.exports is not None:
            return sorted(set(facts.exports))
        names = {d.name for d in facts.definitions if "." not in d.name}
        names.update(facts.assignments)
        names.update(name for owner, scope, name in self.aliases if owner == mod and not scope)
        return sorted(n for n in names if not n.startswith("_") and n != "*")

    def anchor_errors(self) -> dict[str, str]:
        by_anchor = defaultdict(list)
        for mod, file in self.modules.items():
            for d in self.facts[file].definitions:
                if d.anchor:
                    by_anchor[d.anchor].append((file, d.line))
        return {file: f"line {line}: duplicate @adh design_id={anchor}"
                for anchor, sites in by_anchor.items() if len(sites) > 1 for file, line in sites}
