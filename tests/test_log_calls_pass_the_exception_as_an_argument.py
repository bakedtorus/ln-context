"""except 블록의 로깅 호출은 잡은 예외의 글을 미리 지어 메시지에 넣지 않고 예외 객체를 로그 인자로 넘긴다.

로그 레코드가 예외 객체를 ``args`` 에 나르면 처리기와 Formatter가 그 객체를 보고, 레코드의 메시지 틀은 상태 값과 좌표만
싣는 틀로 남는다. 그래서 ``except ... as name`` 의 *name* 을 ``str``·``repr``·``format``·
f-string·``%`` 안에 넣어 메시지를 미리 지은 로깅 호출을 두지 않는다. 이 시험은 ``src`` 를 AST로 읽어 그런 호출이 없음을 본다.

잡는 꼴은 둘이다.

1) 로깅 호출의 인자(메시지와 그 뒤 인자, keyword 인자) 안에서 *name* 이 ``str(...)``·``repr(...)``·``format(...)``·
   ``"...".format(...)`` 의 인자, f-string의 값, ``%`` 의 오른쪽에 들거나, ``name.args`` 가 어디든 든 것.
2) 그 except 블록 안에서 위 꼴로 *name* 의 글을 지은 문자열 식(f-string, ``str``/``repr``/``format``, ``%``·``+``,
   ``or``·``and``, 조건식)을 받은 지역 이름이나 속성 대상(``self._refusal`` 같은)이 로깅 호출의 인자에 든 것 — 메시지를
   미리 지어 둔 자리다. 그런 것에서 다시 지은 것도 같다. 다른 함수의 호출 결과를 받은 것은 세지 않는다(그 값이 글인지
   AST가 답하지 않는다).

함수 경계를 건넌 꼴(예외 글로 지은 사유를 넘겨받아 로그하는 함수)은 이 시험이 다 잡지 못한다.

속성 값(``type(name).__name__``, ``name.errno``, ``name.code``, ``name.strerror`` 같은 것)은 메시지가 아니므로 세지
않는다 — ``name.args`` 만 예외다. 로깅 호출은 수신자의 끝 이름이 logger 꼴(``logger``·``log``·``_log``·``LOGGER``·
``*_logger``·``logging``·``getLogger(...)``)인 수준 메서드 호출이다. 실행기 로그 파일에 쓰는 ``process.log``, 설치기의
``Problem.warning``, argparse의 ``parser.error`` 는 logging 레코드가 아니라서 담지 않는다(설계의 «로그 밖의 자리»).

판정은 임의의 뿌리에 돌리는 함수(:func:`prebuilt_exception_text_sites`)로 두어 심은 위반을 시험한다.
"""

from __future__ import annotations

import ast
import re
import textwrap
from pathlib import Path
from typing import FrozenSet, Iterable, List, Sequence, Set, Tuple

SRC = Path(__file__).resolve().parents[1] / "src"

LEVEL_METHODS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"})
_LOGGER_RECEIVER = re.compile(r"_*([a-z0-9_]*_)?(log|logger)|logging|getlogger")
_STRINGIFYING_CALLS = frozenset({"str", "repr", "format"})


def _receiver_name(receiver: ast.expr) -> str:
    if isinstance(receiver, ast.Attribute):
        return receiver.attr
    if isinstance(receiver, ast.Name):
        return receiver.id
    if isinstance(receiver, ast.Call):
        return _receiver_name(receiver.func)
    return ""


def _is_logging_call(node: ast.AST) -> bool:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
        return False
    if node.func.attr not in LEVEL_METHODS:
        return False
    return bool(_LOGGER_RECEIVER.fullmatch(_receiver_name(node.func.value).lower()))


def _text_uses(node: ast.AST, names: FrozenSet[str]) -> bool:
    """*node* 가 *names* 의 값 자체를 쓰는가 — 속성 값(``.args`` 제외)과 ``type(...)`` 은 쓰지 않는 것으로 친다.

    *names* 에는 지역 이름과 지은 속성 대상(``self._refusal`` 같은, 점으로 이은 글)이 함께 든다.
    """
    if isinstance(node, ast.Attribute) and ast.unparse(node) in names:
        return True
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in names:
        return node.attr == "args"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "type":
        return False
    if isinstance(node, ast.Name):
        return node.id in names
    return any(_text_uses(child, names) for child in ast.iter_child_nodes(node))


def _is_stringifying_call(node: ast.Call) -> bool:
    function = node.func
    if isinstance(function, ast.Name):
        return function.id in _STRINGIFYING_CALLS
    return isinstance(function, ast.Attribute) and function.attr == "format"


def _stringifies(node: ast.AST, names: FrozenSet[str]) -> bool:
    """*node* 아래 어딘가에서 *names* 의 글이 str·repr·format·f-string·% 로 지어지거나 ``name.args`` 가 쓰이는가."""
    for inner in ast.walk(node):
        if isinstance(inner, ast.Call) and _is_stringifying_call(inner):
            if any(_text_uses(argument, names) for argument in [*inner.args, *(k.value for k in inner.keywords)]):
                return True
        elif isinstance(inner, ast.FormattedValue):
            if _text_uses(inner.value, names):
                return True
        elif isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.Mod):
            if _text_uses(inner.right, names):
                return True
        elif isinstance(inner, ast.Attribute) and inner.attr == "args":
            if isinstance(inner.value, ast.Name) and inner.value.id in names:
                return True
    return False


def _builds_text_from(value: ast.AST, exception: str, built: FrozenSet[str]) -> bool:
    """문자열 식 *value* 가 *exception* 의 글이나 이미 지은 변수 *built* 로 지어졌는가 — 다른 함수의 호출에서는 멈춘다."""
    if isinstance(value, ast.JoinedStr):
        return any(
            isinstance(part, ast.FormattedValue)
            and (_text_uses(part.value, frozenset({exception}) | built) or _builds_text_from(part.value, exception, built))
            for part in value.values
        )
    if isinstance(value, ast.Call) and _is_stringifying_call(value):
        return _stringifies(value, frozenset({exception})) or any(
            _text_uses(argument, built) for argument in [*value.args, *(k.value for k in value.keywords)]
        )
    if isinstance(value, ast.BinOp) and isinstance(value.op, (ast.Mod, ast.Add)):
        if isinstance(value.op, ast.Mod) and _text_uses(value.right, frozenset({exception})):
            return True
        return _builds_text_from(value.left, exception, built) or _builds_text_from(value.right, exception, built)
    if isinstance(value, ast.BoolOp):
        return any(_builds_text_from(part, exception, built) for part in value.values)
    if isinstance(value, ast.IfExp):
        return _builds_text_from(value.body, exception, built) or _builds_text_from(value.orelse, exception, built)
    if isinstance(value, ast.Name):
        return value.id in built
    if isinstance(value, ast.Attribute):
        return ast.unparse(value) in built
    return False


def _assigned_place(target: ast.expr) -> str:
    """대입 대상의 이름 — 지역 이름은 그 이름, 이름에서 이어진 속성(``self._refusal``)은 점으로 이은 글, 그 밖은 빈 글."""
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        inner: ast.expr = target
        while isinstance(inner, ast.Attribute):
            inner = inner.value
        if isinstance(inner, ast.Name):
            return ast.unparse(target)
    return ""


def _built_names(handler: ast.ExceptHandler) -> FrozenSet[str]:
    """except 블록 안에서 예외의 글로 지은 문자열을 받은 지역 이름과 속성 대상 — 지은 것에서 다시 지은 것까지."""
    assert handler.name is not None
    built: Set[str] = set()
    grown = True
    while grown:
        grown = False
        for node in ast.walk(handler):
            if isinstance(node, ast.Assign):
                targets: Sequence[ast.expr] = node.targets
                value = node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            if not _builds_text_from(value, handler.name, frozenset(built)):
                continue
            for target in targets:
                place = _assigned_place(target)
                if place and place != handler.name and place not in built:
                    built.add(place)
                    grown = True
    return frozenset(built)


def _call_arguments(call: ast.Call) -> List[ast.expr]:
    return [*call.args, *(keyword.value for keyword in call.keywords)]


def sites_in_source(source: str, label: str) -> List[Tuple[str, int, str]]:
    """한 파일의 위반 — (파일 이름표, 줄, 그 except 이름)."""
    tree = ast.parse(source)
    found: List[Tuple[str, int, str]] = []

    def visit(node: ast.AST, scopes: Tuple[Tuple[str, FrozenSet[str]], ...]) -> None:
        if isinstance(node, ast.ExceptHandler) and node.name:
            scopes = scopes + ((node.name, _built_names(node)),)
        if scopes and _is_logging_call(node):
            assert isinstance(node, ast.Call)
            for exception, built in scopes:
                arguments = _call_arguments(node)
                if any(_stringifies(argument, frozenset({exception})) for argument in arguments) or any(
                    _text_uses(argument, built) for argument in arguments
                ):
                    found.append((label, node.lineno, exception))
                    break
        for child in ast.iter_child_nodes(node):
            visit(child, scopes)

    visit(tree, ())
    return found


def prebuilt_exception_text_sites(root: Path) -> List[Tuple[str, int, str]]:
    """*root* 아래 .py 파일 전부의 위반 — (root 기준 경로, 줄, except 이름), 경로와 줄 순서."""
    found: List[Tuple[str, int, str]] = []
    for path in sorted(root.rglob("*.py")):
        found.extend(sites_in_source(path.read_text(encoding="utf-8"), path.relative_to(root).as_posix()))
    return found


def _render(sites: Iterable[Tuple[str, int, str]]) -> str:
    return "\n".join(f"  {path}:{line} — except name {name!r}" for path, line, name in sites)


def test_src_logging_calls_pass_the_caught_exception_as_an_argument() -> None:
    sites = prebuilt_exception_text_sites(SRC)
    assert not sites, (
        "logging calls inside except blocks build the caught exception's text into the message beforehand "
        "; pass the exception object as a log argument instead:\n" + _render(sites)
    )


_PLANTED_VIOLATIONS = textwrap.dedent(
    '''
    import logging
    logger = logging.getLogger(__name__)

    def planted(path):
        try:
            pass
        except OSError as e:
            logger.warning(f"failed: {e}")                       # 1 f-string
            logger.warning("failed: %s", str(e))                 # 2 str
            logger.warning("failed: %r" % (e,))                  # 3 %
            logger.error("failed: {}".format(e))                 # 4 .format
            logger.error("failed: %s", repr(e))                  # 5 repr
            logger.error("failed: %s", e.args)                   # 6 e.args
            reason = f"{type(e).__name__}: {e}"
            logger.error("failed — %s", reason)                  # 7 prebuilt variable
            note = "cannot read " + reason
            logging.getLogger("x").error("x %s", note)           # 8 rebuilt variable, getLogger receiver
            self_log = logger
            self_log.info("%s", f"{e!r}")                        # 9 *_log receiver, f-string !r
            try:
                pass
            except ValueError as inner:
                logger.debug("outer %s", str(e))                 # 10 outer name inside a nested handler

    class Holder:
        def claim(self, places):
            try:
                pass
            except OSError as failed:
                self._refusal = f"the maintenance lock {places.lock_path} cannot be taken: {failed}"
                logger.error("not claimed — %s", self._refusal)   # 11 attribute target, maintenance holder form
                name = "EACCES"
                self._ring_absent_reason = f"{name}: {failed.strerror or failed}"
                logger.error("ring — %s (%s)", self._ring_absent_reason, places)  # 12 attribute target, ring form
                self.state.reason = "held: " + self._refusal
                logger.warning("held — %s", self.state.reason)   # 13 nested attribute rebuilt from a built one
    '''
)

_PLANTED_COMPLIANT = textwrap.dedent(
    '''
    import logging
    logger = logging.getLogger(__name__)

    class Problem:
        @classmethod
        def warning(cls, text):
            return text

    def compliant(process, path):
        try:
            pass
        except OSError as e:
            logger.warning("failed: %s", e)
            logger.warning("failed: %s (%s) errno=%s", type(e).__name__, e.strerror or e, e.errno)
            logger.warning(f"failed with {type(e).__name__} errno={e.errno} code={e.code}")
            count = drop_unwritten(f"dropped because {e}")
            logger.error("dropped=%s", count)
            reason = f"{type(e).__name__}: {e}"
            process.reason = f"{type(e).__name__}: {e}"
            logger.error("refused — %s", process.code)
            process.count = len(f"{e}")
            logger.error("refused — %s", process.count)
            Problem.warning(f"failed: {e}")
            process.log("runner", f"failed: {e}")
            return reason
        logger.info(f"after the handler: {e}")
    '''
)


def test_planted_violations_are_each_found(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "planted.py").write_text(_PLANTED_VIOLATIONS, encoding="utf-8")
    sites = prebuilt_exception_text_sites(tmp_path)
    lines = _PLANTED_VIOLATIONS.splitlines()
    marked = sorted(
        index + 1 for index, line in enumerate(lines) if re.search(r"# \d+ ", line)
    )
    assert [line for _, line, _ in sites] == marked, _render(sites)
    assert {name for _, _, name in sites} == {"e", "failed"}
    assert all(path == "pkg/planted.py" for path, _, _ in sites)


def test_compliant_calls_and_non_logging_calls_are_not_found(tmp_path: Path) -> None:
    (tmp_path / "compliant.py").write_text(_PLANTED_COMPLIANT, encoding="utf-8")
    assert prebuilt_exception_text_sites(tmp_path) == []
