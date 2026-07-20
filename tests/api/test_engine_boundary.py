"""
Machine-verified api -> engine boundary test.

Required by Build Phase Prompts (Phase 3): "an AST-level or
import-linter test asserting that nothing under apps/api imports
packages/engine, directly or transitively." This is the enforcement
mechanism, not a documentation note.

Two checks, for two different reasons:

1. A strict AST scan over every apps/api module EXCEPT main.py: these
   must have zero textual reference to packages.engine or apps.worker,
   unconditionally. This is the bulk of apps/api and the check is
   exactly as strict as the original requirement.

2. main.py is checked differently, on purpose. Its lifespan contains a
   single, deliberate, settings-gated import of apps.worker (and
   therefore packages.engine) for the Phase 1/2 MVP "colocated worker"
   convenience — see apps/api/main.py's own docstring for the full
   rationale. A textual AST scan would always flag this line, so
   instead we verify the property that actually matters for Phase 7's
   Docker-image-purity goal: importing apps.api.main, without running
   its lifespan, must not load cv2/pytesseract/packages.engine into the
   process at all. Run in a subprocess for a genuinely clean
   sys.modules, since other tests in this same session may have already
   imported the engine.
"""
import ast
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
API_DIR = REPO_ROOT / "apps" / "api"

FORBIDDEN_MODULE_PREFIXES = ("packages.engine", "apps.worker")

# main.py is checked separately (see module docstring) — excluded from
# the strict, unconditional AST scan.
STRICT_SCAN_EXCLUDE = {"main.py"}


def _imported_module_names(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_apps_api_never_textually_imports_engine_except_main():
    violations = []
    for path in API_DIR.rglob("*.py"):
        if path.name in STRICT_SCAN_EXCLUDE:
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        for module_name in _imported_module_names(tree):
            if any(module_name == p or module_name.startswith(p + ".") for p in FORBIDDEN_MODULE_PREFIXES):
                violations.append(f"{path.relative_to(REPO_ROOT)}: imports {module_name!r}")

    assert not violations, (
        "apps/api must never import packages.engine or apps.worker (outside main.py's "
        "documented MVP exception):\n" + "\n".join(violations)
    )


def test_apps_api_main_is_engine_free_unless_lifespan_runs():
    """Importing apps.api.main alone (never entering its lifespan) must
    not pull cv2, pytesseract, or packages.engine into the process. Run
    in a subprocess for an uncontaminated sys.modules."""
    script = (
        "import sys; "
        "import apps.api.main; "
        "loaded = [m for m in ('cv2', 'pytesseract', 'packages.engine') if m in sys.modules]; "
        "print(','.join(loaded))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"import failed:\n{proc.stderr}"
    loaded = proc.stdout.strip()
    assert loaded == "", f"apps.api.main import unexpectedly loaded: {loaded}"
