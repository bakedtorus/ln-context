"""The full tree supplies every refusal case."""
import ast
import importlib
from pathlib import Path
from typing import Iterator, List, Set

from lncontext.interface_text import REFUSAL_CASE_CODES

_SRC = Path(__file__).resolve().parents[2] / "src"
# 거절을 짓는 이름들 — 첫 인자(또는 case=)가 경우 이름이다.
_BUILDERS = {
    "Refusal",
    "fix_argument",
    "argument_refusal",
    "_own_refusal",
    "_refuse",
    "_own_recent_refusal",
    "project_text_refusal",
    "RequestEvidenceError",
}
# 경우 이름을 그대로 넘겨 받는 helper의 매개변수 이름 — 이 이름의 변수는 표를 거친 값이다.
_FORWARDED = {"case", "reason_tag", "refusal", "absence", "one", "rejected"}
_FORWARDED_ATTRIBUTES = {"case", "code", "reason_tag"}


def _case_strings(node: ast.AST) -> List[str]:
    return [one.value for one in ast.walk(node) if isinstance(one, ast.Constant) and isinstance(one.value, str)]


def _case_argument(call: ast.Call) -> ast.AST | None:
    for keyword in call.keywords:
        if keyword.arg == "case":
            return keyword.value
    # project_text 거절은 사유 태그가 곧 경우 이름이다 — 둘째 인자.
    position = 1 if _builder_name(call) == "project_text_refusal" else 0
    return call.args[position] if len(call.args) > position else None


def _builder_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


# 이 거절 값객체나 그 helper를 쓰는 모듈의 표지 — 다른 패키지의 같은 이름(설치기의 Refusal 같은 것)은 보지 않는다.
_USES_REFUSAL = (
    "lncontext.body.refusal import",
    "import fix_argument",
    "fix_argument,",
    "import argument_refusal",
    "argument_refusal,",
    "RequestEvidenceError(",
)


def _dotted(path: Path) -> str:
    return ".".join(path.relative_to(_SRC).with_suffix("").parts)


def _modules() -> Iterator[Path]:
    for package in ("lncontext", "lncontextservice", "lnhermes"):
        for path in sorted((_SRC / package).rglob("*.py")):
            if "installer" in path.parts:
                continue  # 설치기의 Refusal 은 CLI 문면의 다른 값객체다.
            source = path.read_text(encoding="utf-8")
            if path.name in {"refusal.py", "write_checks.py", "request_shape.py"} or any(
                mark in source for mark in _USES_REFUSAL
            ):
                yield path


def test_every_refusal_construction_names_a_case_of_the_table() -> None:
    """정적 시험 — 거절을 짓는 호출마다 경우 이름이 있고, 거기 적힌 이름은 표 안이다.

    경우를 이름하지 않은 호출(첫 인자가 코드 상수이거나 비었다)과 표 밖의 이름이 모두 실패다. 변수로 넘기는
    자리는 그 변수가 경우를 받아 넘기는 helper의 매개변수이거나 다른 거절의 경우일 때만 허용한다.
    표의 경우 가운데 어느 자리에서도 이름되지 않는 것도 실패다(죽은 줄).
    """
    named: Set[str] = set()
    problems: List[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and (target.id.endswith("_CASES") or target.id == "case")
                for target in node.targets
            ):
                named.update(_case_strings(node.value))
            if not isinstance(node, ast.Call) or _builder_name(node) not in _BUILDERS:
                continue
            if _builder_name(node) == "Refusal" and isinstance(node.func, ast.Attribute):
                continue
            argument = _case_argument(node)
            where = f"{path.relative_to(_SRC)}:{node.lineno}"
            if argument is None:
                problems.append(f"{where} names no case")
                continue
            strings = _case_strings(argument)
            if strings:
                named.update(strings)
                problems.extend(f"{where} names {one!r}, outside the table"
                                for one in strings if one not in REFUSAL_CASE_CODES)
                continue
            if isinstance(argument, ast.Name) and argument.id.isupper():
                # 모듈 상수 — 그 값을 읽어 표와 대조한다.
                value = getattr(importlib.import_module(_dotted(path)), argument.id)
                named.add(value)
                if value not in REFUSAL_CASE_CODES:
                    problems.append(f"{where} names {value!r}, outside the table")
                continue
            roots = [one.id for one in ast.walk(argument) if isinstance(one, ast.Name)]
            label = roots[0] if roots else ""
            # 다른 거절이나 거절 사유를 그대로 넘기는 자리(``refused.reason_tag``·``rejected.code``) — 받는 helper가
            # 표 안인지를 생성에서 본다.
            forwarded_attribute = isinstance(argument, ast.Attribute) and argument.attr in _FORWARDED_ATTRIBUTES
            if not (label in _FORWARDED or label.endswith("_CASES") or forwarded_attribute):
                problems.append(f"{where} names its case through {ast.unparse(argument)!r}")
    assert problems == [], "\n".join(problems)
    assert sorted(set(REFUSAL_CASE_CODES) - named) == []
