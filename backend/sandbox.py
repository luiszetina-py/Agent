from __future__ import annotations

import ast
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable, Optional

from config import SANDBOX_ROOT
from models import ExecutionResult, TestCaseResult

BLOCKED_MODULES = {
    "os",
    "subprocess",
    "shutil",
    "socket",
    "http",
    "urllib",
    "requests",
    "httpx",
    "ftplib",
    "smtplib",
    "telnetlib",
    "ctypes",
    "cffi",
    "pickle",
    "marshal",
    "importlib",
    "sys",
    "pathlib",
    "io",
    "tempfile",
    "glob",
    "pty",
    "fcntl",
    "signal",
    "multiprocessing",
}

ALLOWED_DOMAIN_MODULES = {
    "__future__",
    "abc",
    "collections",
    "concurrent",
    "contextlib",
    "copy",
    "dataclasses",
    "datetime",
    "decimal",
    "enum",
    "functools",
    "hashlib",
    "itertools",
    "json",
    "logging",
    "math",
    "pydantic",
    "queue",
    "re",
    "statistics",
    "threading",
    "time",
    "typing",
    "uuid",
}

ALLOWED_TEST_EXTRA_MODULES = {
    "pytest",
    "unittest",
    "aero_dispatch",
    "system_b_baseline",
    "system_b_evolved",
}

BLOCKED_CALLS = {"eval", "exec", "__import__", "compile", "open", "breakpoint"}


class SandboxSecurityError(ValueError):
    """Raised when generated code fails AST safety validation."""


def validate_ast_security(
    code: str,
    *,
    is_test_file: bool = False,
    extra_allowed_modules: Optional[Iterable[str]] = None,
) -> None:
    """Parse Python AST and enforce strict import and builtin call allowlists."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise SandboxSecurityError(f"SyntaxError at line {e.lineno}: {e.msg}") from e

    allowed = set(ALLOWED_DOMAIN_MODULES)
    if is_test_file:
        allowed.update(ALLOWED_TEST_EXTRA_MODULES)
    if extra_allowed_modules:
        allowed.update(extra_allowed_modules)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in BLOCKED_MODULES or root_mod not in allowed:
                    raise SandboxSecurityError(
                        f"Disallowed import '{alias.name}' detected in sandboxed code."
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root_mod = node.module.split(".")[0]
                if root_mod in BLOCKED_MODULES or root_mod not in allowed:
                    raise SandboxSecurityError(
                        f"Disallowed 'from {node.module} import ...' detected in sandboxed code."
                    )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALLS:
                raise SandboxSecurityError(
                    f"Disallowed builtin call '{node.func.id}()' detected in sandboxed code."
                )
            if isinstance(node.func, ast.Attribute) and node.func.attr in {"system", "popen", "execv", "spawn"}:
                raise SandboxSecurityError(
                    f"Disallowed method call '.{node.func.attr}()' detected in sandboxed code."
                )


def create_sandbox_dir(run_id: str) -> Path:
    run_dir = (SANDBOX_ROOT / run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def write_sandbox_file(
    run_dir: Path,
    filename: str,
    content: str,
    *,
    validate_security: bool = True,
    is_test_file: bool = False,
    extra_allowed_modules: Optional[Iterable[str]] = None,
) -> Path:
    if validate_security:
        validate_ast_security(
            content,
            is_test_file=is_test_file,
            extra_allowed_modules=extra_allowed_modules,
        )
    target = (run_dir / Path(filename).name).resolve()
    target.write_text(content, encoding="utf-8")
    return target


def write_dual_conftest(run_dir: Path) -> Path:
    """Write deterministic pytest conftest.py that injects --variant=baseline|evolved."""
    conftest_code = (
        "import importlib\n"
        "import pytest\n\n"
        "def pytest_addoption(parser):\n"
        "    parser.addoption('--variant', action='store', default='baseline')\n\n"
        "@pytest.fixture(scope='module')\n"
        "def domain_mod(request):\n"
        "    variant = request.config.getoption('--variant')\n"
        "    mod_name = 'system_b_baseline' if variant == 'baseline' else 'system_b_evolved'\n"
        "    return importlib.import_module(mod_name)\n"
    )
    target = run_dir / "conftest.py"
    target.write_text(conftest_code, encoding="utf-8")
    return target


def _parse_junit_xml(xml_path: Path) -> list[TestCaseResult]:
    if not xml_path.exists():
        return []
    results: list[TestCaseResult] = []
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        for tc in root.iter("testcase"):
            name = tc.attrib.get("name", "unknown_test")
            dur_ms = round(float(tc.attrib.get("time", "0.0")) * 1000.0, 2)
            failure = tc.find("failure")
            error = tc.find("error")
            skipped = tc.find("skipped")
            if failure is not None:
                msg = (failure.attrib.get("message") or "") + "\n" + (failure.text or "")
                results.append(
                    TestCaseResult(
                        name=name,
                        status="FAIL",
                        duration_ms=dur_ms,
                        failure_message=msg.strip()[:1800],
                    )
                )
            elif error is not None:
                msg = (error.attrib.get("message") or "") + "\n" + (error.text or "")
                results.append(
                    TestCaseResult(
                        name=name,
                        status="ERROR",
                        duration_ms=dur_ms,
                        failure_message=msg.strip()[:1800],
                    )
                )
            elif skipped is not None:
                results.append(TestCaseResult(name=name, status="SKIPPED", duration_ms=dur_ms))
            else:
                results.append(TestCaseResult(name=name, status="PASS", duration_ms=dur_ms))
    except Exception:
        return []
    return results


def run_pytest_in_sandbox(
    run_dir: Path,
    test_filename: str,
    *,
    variant: str,
    extra_args: Optional[list[str]] = None,
    timeout_sec: int = 15,
) -> ExecutionResult:
    xml_path = run_dir / f"junit_{variant}.xml"
    if xml_path.exists():
        xml_path.unlink()

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        test_filename,
        "-v",
        "--tb=short",
        "--no-header",
        f"--junitxml={xml_path.name}",
    ]
    if extra_args:
        cmd.extend(extra_args)

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(run_dir),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        exit_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr = f"Pytest execution timed out after {timeout_sec}s"
        exit_code = 124

    tests = _parse_junit_xml(xml_path)
    passed = sum(1 for t in tests if t.status == "PASS")
    failed = sum(1 for t in tests if t.status == "FAIL")
    errors = sum(1 for t in tests if t.status == "ERROR")
    total = len(tests)

    # If collection itself crashed before tests ran, synthesize an ERROR case
    if total == 0 and exit_code != 0:
        tests = [
            TestCaseResult(
                name="collection_or_syntax",
                status="ERROR",
                duration_ms=duration_ms,
                failure_message=(stdout + "\n" + stderr).strip()[:1800],
            )
        ]
        errors = 1
        total = 1

    pass_rate = round((passed / total) * 100.0, 1) if total > 0 else 0.0
    return ExecutionResult(
        variant=variant,
        passed=passed,
        failed=failed,
        errors=errors,
        total=total,
        pass_rate=pass_rate,
        exit_code=exit_code,
        duration_ms=duration_ms,
        tests=tests,
        stdout=stdout,
        stderr=stderr,
    )
