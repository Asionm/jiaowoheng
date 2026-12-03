"""Enforce public cross-module import entry points, including relative imports."""

import ast
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
errors = []
for path in (root / "apps/api/app/modules").rglob("*.py"):
    relative = path.relative_to(root / "apps/api")
    current = relative.parts[2]
    package = list(relative.with_suffix("").parts[:-1])
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        targets = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            prefix = ".".join(package[: len(package) - node.level + 1]) if node.level else ""
            module = ".".join(v for v in [prefix, node.module or ""] if v)
            targets = [module + "." + alias.name for alias in node.names]
        for target in targets:
            parts = target.split(".")
            if len(parts) > 2 and parts[:2] == ["app", "modules"] and parts[2] != current:
                if len(parts) < 4 or parts[3] != "public":
                    errors.append(
                        f"{relative}:{node.lineno}: cross-module import must use public.py"
                    )
    if "domain" in relative.parts:
        source = path.read_text(encoding="utf-8")
        if re.search(r"^(?:from|import) (?:fastapi|psycopg|sqlalchemy)\b", source, re.MULTILINE):
            errors.append(f"{relative}: domain must not import web/database frameworks")

features = root / "apps/web/src/features"
for path in features.rglob("*"):
    if path.suffix not in {".ts", ".tsx"}:
        continue
    current = path.relative_to(features).parts[0]
    for specifier in re.findall(
        r"(?:from\s+|import\s*)['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8")
    ):
        if not specifier.startswith("."):
            continue
        resolved = (path.parent / specifier).resolve()
        if resolved.is_relative_to(features):
            parts = resolved.relative_to(features).parts
            if parts[0] != current and len(parts) > 1 and parts[1] not in {"index", "index.ts"}:
                errors.append(f"{path.relative_to(root)}: use feature public index: {specifier}")
dart_features = root / "apps/client/lib/features"
for path in dart_features.rglob("*.dart"):
    current = path.relative_to(dart_features).parts[0]
    for specifier in re.findall(
        r"(?:import|export)\s+['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8")
    ):
        if not specifier.startswith("."):
            continue
        resolved = (path.parent / specifier).resolve()
        if resolved.is_relative_to(dart_features):
            parts = resolved.relative_to(dart_features).parts
            if parts[0] != current and parts[-1] != "public.dart":
                errors.append(f"{path.relative_to(root)}: use feature public.dart: {specifier}")
if errors:
    print("\n".join(errors))
    sys.exit(1)
print("Architecture boundaries passed")
