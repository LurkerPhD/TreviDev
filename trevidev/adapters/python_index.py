"""Bind per-file facts against exactly one snapshot's module table."""
from __future__ import annotations

import builtins
from collections import defaultdict
from dataclasses import dataclass
from importlib.util import resolve_name
from pathlib import PurePosixPath

from .python_facts import Call, Definition, FileFacts, ImportSite


_DYNAMIC_BUILTINS = frozenset(("getattr", "setattr", "delattr", "exec", "eval", "__import__", "globals", "locals"))
_SAFE_BUILTINS = frozenset(dir(builtins)) - _DYNAMIC_BUILTINS
_COMMON_METHODS = frozenset((
    "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines", "join", "replace",
    "removeprefix", "removesuffix", "startswith", "endswith", "lower", "upper", "format",
    "encode", "decode", "partition", "rpartition", "count", "find", "index",
    "append", "extend", "insert", "pop", "remove", "clear", "copy", "sort", "reverse",
    "get", "setdefault", "update", "keys", "values", "items", "add", "discard",
    "union", "intersection", "difference", "read_bytes", "read_text", "write_bytes",
    "write_text", "exists", "is_file", "is_dir", "mkdir", "unlink", "resolve",
    "as_posix", "relative_to", "is_relative_to", "glob", "rglob", "stat",
    "with_name", "with_suffix", "iterdir", "chmod", "symlink_to",
    "model_dump", "model_dump_json", "model_validate", "model_copy",
    "close", "flush", "write", "read", "readline", "execute", "executescript",
    "fetchone", "fetchall", "commit", "rollback",
))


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
    def __init__(self, files: dict[str, FileFacts]) -> None:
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
        self.project_roots: set[str] = {mod.partition(".")[0] for mod in (*self.modules, *self.ambiguous)}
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

    def import_target(self, mod: str, site: ImportSite) -> tuple[str, str, str | None]:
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

    def lookup(self, mod: str, scope: str, name: str, depth: int = 0) -> Binding:
        # A value parameter may shadow an import in the same module.
        file = self.facts[self.modules[mod]]
        parts = scope.split(".") if scope else []
        for idx in range(len(parts), -1, -1):
            parent = ".".join(parts[:idx])
            locals_ = file.locals.get(parent, {})
            if name in locals_:
                return self._resolve_value_hint(mod, parent, locals_[name], "", depth)
            alias = self.aliases.get((mod, parent, name))
            if alias:
                return self.follow(alias.name, alias.certain)
            qualified = ".".join(filter(None, (mod, parent, name)))
            if qualified in self.definitions:
                return self.follow(qualified)
        return Binding("", False)

    def _split_top_level(self, text: str, sep: str) -> list[str]:
        parts: list[str] = []
        depth, start = 0, 0
        for idx, ch in enumerate(text):
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth = max(0, depth - 1)
            elif ch == sep and depth == 0:
                parts.append(text[start:idx].strip())
                start = idx + 1
        parts.append(text[start:].strip())
        return parts

    def _unwrap_once(self, cur: str) -> str | None:
        if "|" in cur:
            arms = [a for a in self._split_top_level(cur, "|") if a and a != "None"]
            return arms[0] if len(arms) == 1 else ""
        if cur.endswith("]") and "[" in cur:
            head, _, inner = cur[:-1].partition("[")
            base = head.strip().rsplit(".", 1)[-1]
            if base in {"Optional", "Final", "ClassVar", "Annotated"}:
                return self._split_top_level(inner, ",")[0]
            if base == "Union":
                arms = [a for a in self._split_top_level(inner, ",") if a and a != "None"]
                return arms[0] if len(arms) == 1 else ""
            return head.strip()
        return None

    def _unwrap_hint(self, hint: str) -> str:
        cur = hint.strip()
        for _ in range(4):
            nxt = self._unwrap_once(cur)
            if nxt is None:
                return cur
            if not nxt:
                return ""
            cur = nxt
        return cur

    def type_hint(self, mod: str, hint: str, class_scope: str = "") -> Binding:
        if not hint:
            return Binding("", False)
        clean = hint.strip()
        if clean.startswith("@"):
            return self._resolve_value_hint(mod, "", clean, class_scope)
        if clean in {"Self", "typing.Self", "typing_extensions.Self"}:
            return self.follow(mod + "." + class_scope, False) if class_scope else Binding("", False)
        clean = self._unwrap_hint(clean)
        if not clean:
            return Binding("", False)
        first, _, tail = clean.partition(".")
        alias = self.aliases.get((mod, "", first))
        base = alias.name if alias else mod + "." + first
        name = base + "." + tail if tail else base
        return self.follow(name, False)

    def _resolve_value_hint(self, mod: str, scope: str, hint: str, class_scope: str, depth: int = 0) -> Binding:
        if not hint or depth >= 4:
            return Binding("", False)
        if hint.startswith("@call:"):
            chain = hint[6:].split(".")
            binding = self._eval_chain(mod, scope, chain, depth + 1)
            defn = self.definitions.get(binding.name)
            if defn is None:
                return Binding("", False)
            if defn.is_class:
                return Binding(binding.name, False)
            return self.type_hint(self.owners[binding.name], defn.returns, class_scope)
        if hint.startswith("@"):
            return self.follow(mod + "." + hint[1:], False)
        return self.type_hint(mod, hint, class_scope)

    def _class_ancestors(self, cls_qname: str) -> list[str]:
        order: list[str] = []
        queue: list[str] = [cls_qname]
        seen: set[str] = set()
        while queue:
            cur = queue.pop(0)
            if cur in seen or cur not in self.definitions:
                continue
            seen.add(cur)
            order.append(cur)
            owner_mod = self.owners.get(cur, "")
            for base_expr in self.definitions[cur].bases:
                b = self.type_hint(owner_mod, base_expr)
                if b.name and b.name in self.definitions and self.definitions[b.name].is_class:
                    queue.append(b.name)
        return order

    def _class_member(self, cls_qname: str, token: str, certain: bool, depth: int) -> Binding:
        for anc in self._class_ancestors(cls_qname):
            anc_def = self.definitions[anc]
            anc_owner = self.owners[anc]
            if token in anc_def.fields:
                return self._resolve_value_hint(anc_owner, "", anc_def.fields[token], anc_def.name, depth + 1)
            if token in anc_def.call_fields:
                return self._resolve_value_hint(anc_owner, "", anc_def.call_fields[token], anc_def.name, depth + 1)
            member_qname = anc + "." + token
            if member_qname in self.definitions:
                mdef = self.definitions[member_qname]
                if mdef.is_property:
                    return self.type_hint(self.owners[member_qname], mdef.returns, anc_def.name)
                return Binding(member_qname, certain and anc == cls_qname)
        return Binding("", False)

    def _super_binding(self, mod: str, scope: str) -> list[str]:
        parts = scope.split(".") if scope else []
        for idx in range(len(parts), 0, -1):
            candidate = mod + "." + ".".join(parts[:idx])
            defn = self.definitions.get(candidate)
            if defn is not None and defn.is_class:
                return self._class_ancestors(candidate)[1:]
        return []

    def _enclosing_class_name(self, symbol_qname: str) -> str:
        owner_mod = self.owners.get(symbol_qname, "")
        parent_qname = symbol_qname.rpartition(".")[0]
        parent_def = self.definitions.get(parent_qname)
        if parent_def is not None and parent_def.is_class and owner_mod:
            return parent_qname.removeprefix(owner_mod + ".")
        return ""

    def _step_chain(self, binding: Binding, token: str, depth: int) -> Binding:
        definition = self.definitions.get(binding.name)
        if token == "()":
            if definition is None:
                return Binding("", False)
            if definition.is_class:
                return Binding(binding.name, False)
            return self.type_hint(self.owners[binding.name], definition.returns, self._enclosing_class_name(binding.name))
        if definition and definition.is_class:
            return self._class_member(binding.name, token, binding.certain, depth)
        return self.follow(binding.name + "." + token, binding.certain)

    def _eval_chain(self, mod: str, scope: str, chain: list[str], depth: int = 0) -> Binding:
        if not chain:
            return Binding("", False)
        if chain[:2] == ["super", "()"] and len(chain) >= 3:
            for base_cls in self._super_binding(mod, scope):
                binding = self._class_member(base_cls, chain[2], False, depth)
                for token in chain[3:]:
                    binding = self._step_chain(binding, token, depth)
                    if not binding.name:
                        break
                if binding.name:
                    return binding
            return Binding("", False)
        binding = self.lookup(mod, scope, chain[0], depth)
        for token in chain[1:]:
            binding = self._step_chain(binding, token, depth)
            if not binding.name:
                break
        return binding

    def call_target(self, mod: str, site: Call) -> Binding:
        binding = self._eval_chain(mod, site.scope, site.chain)
        definition = self.definitions.get(binding.name)
        if definition is None:
            return Binding("", False)
        return Binding(binding.name, binding.certain and not definition.decorated)

    def _is_external_alias(self, alias: Binding) -> bool:
        name = alias.name
        root = name.partition(".")[0]
        local = name in self.owners or name in self.definitions or name in self.modules or root in self.modules
        return not local and name != "importlib" and not name.startswith("importlib.")

    def _is_locally_shadowed(self, mod: str, site: Call, head: str) -> bool:
        facts = self.facts[self.modules[mod]]
        if "*" in facts.bindings or head in facts.locals.get(site.scope, {}):
            return True
        return (mod + "." + head) in self.definitions or head in facts.assignments

    def is_noise_call(self, mod: str, site: Call) -> bool:
        if not site.chain:
            return False
        head = site.chain[0]
        if head == "@literal":
            return True
        if head in _DYNAMIC_BUILTINS:
            return False
        if not self._is_locally_shadowed(mod, site, head):
            if len(site.chain) == 1 and head in _SAFE_BUILTINS:
                return True
            alias = self.aliases.get((mod, site.scope, head)) or self.aliases.get((mod, "", head))
            if alias is not None:
                return self._is_external_alias(alias) and alias.name.partition(".")[0] not in self.project_roots
        return len(site.chain) >= 2 and site.chain[-1] in _COMMON_METHODS and (mod + "." + head) not in self.definitions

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
        return {file: f"line {line}: duplicate @trevidev design_id={anchor}"
                for anchor, sites in by_anchor.items() if len(sites) > 1 for file, line in sites}
