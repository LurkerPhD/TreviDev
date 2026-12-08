"""C/C++-specific static test file seed classification."""
from __future__ import annotations

import re

_CPP_FRAMEWORKS: tuple[tuple[str, str], ...] = (
    ("gtest", "gtest/gtest.h"),
    ("gmock", "gmock/gmock.h"),
    ("catch2", "catch2/"),
    ("doctest", "doctest"),
    ("boost_test", "boost/test/"),
)
_CPP_TEST_MACROS = re.compile(
    r"^\s*(?:TEST|TEST_F|TEST_P|TYPED_TEST|TEST_CASE|SCENARIO|DOCTEST_TEST_CASE|BOOST_AUTO_TEST_CASE)\s*\(",
    re.MULTILINE,
)
_TEST_DIR_NAMES: frozenset[str] = frozenset({"tests", "test", "__tests__"})
_TEST_STEM_RE = re.compile(r"(?:^test_.*|.*(?:_test|_unittest|_tests))$")


def _cpp_content_signals(raw: bytes) -> list[str]:
    text = raw.decode("utf-8", errors="replace")
    signals: list[str] = []
    fws = sorted(name for name, token in _CPP_FRAMEWORKS if token in text)
    if fws:
        signals.append("ast:framework:" + ",".join(fws))
    if _CPP_TEST_MACROS.search(text):
        signals.append("ast:test_macro")
    return signals


def _cpp_path_signals(path: str) -> list[str]:
    parts = path.split("/")
    leaf = parts[-1]
    stem = leaf.rsplit(".", 1)[0] if "." in leaf else leaf
    signals: list[str] = []
    if any(seg in _TEST_DIR_NAMES for seg in parts[:-1]):
        signals.append("path:test_dir")
    if _TEST_STEM_RE.match(stem):
        signals.append("path:test_name")
    return signals


def classify_cpp_test_seeds(files: dict[str, bytes], blind: bool = False) -> dict[str, list[str]]:
    """Classify C/C++ test files deterministically via include/macro signals and optional path priors."""
    reasons: dict[str, list[str]] = {}
    for path in sorted(p for p in files if p != "compile_commands.json"):
        signals = _cpp_content_signals(files[path])
        if not blind:
            signals.extend(_cpp_path_signals(path))
        if signals:
            reasons[path] = signals
    return reasons
