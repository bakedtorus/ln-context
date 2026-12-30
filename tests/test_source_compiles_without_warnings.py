"""``src`` 의 모든 모듈은 컴파일 경고 없이 컴파일된다.

컴파일 경고(raw가 아닌 문자열의 ``"\\ "`` 같은 잘못된 이스케이프가 내는 ``SyntaxWarning``)는 바이트코드 캐시가 없는 첫
컴파일에서만 stderr로 나온다. 그래서 캐시가 선 체크아웃에서는 보이지 않고, 새 worktree·새벽 회귀가 커밋된 HEAD를 따로
푼 자리·Hermes 컨테이너의 첫 적재에서만 나타나며, stderr가 비어 있기를 단언하는 훅 왕복 시험을 깬다. 이 시험은 캐시를
거치지 않고 ``compile`` 을 직접 불러, 그 경고를 오류로 바꾼 채 ``src`` 전체를 컴파일한다.

판정은 임의의 뿌리에 돌리는 함수(:func:`compile_warning_sites`)로 두어 심은 위반을 시험한다.
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import List, Tuple

SRC = Path(__file__).resolve().parents[1] / "src"


def compile_warning_sites(root: Path) -> List[Tuple[str, int, str]]:
    """*root* 아래 ``.py`` 파일 가운데 컴파일이 경고나 문법 오류를 내는 자리 — (상대 경로, 줄, 문면), 경로 차례."""
    sites: List[Tuple[str, int, str]] = []
    for path in sorted(root.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        relative = path.relative_to(root).as_posix()
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            try:
                compile(source, str(path), "exec", dont_inherit=True)
            except SyntaxError as error:
                sites.append((relative, error.lineno or 0, error.msg))
            except Warning as warning:
                sites.append((relative, 0, str(warning)))
    return sites


def test_src_compiles_without_warnings() -> None:
    sites = compile_warning_sites(SRC)
    assert sites == [], "compile warnings in src: " + "; ".join(f"{p}:{n} {m}" for p, n, m in sites)


def test_planted_invalid_escape_is_found(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "bad.py").write_text('"""a `name`\\ (b)"""\n', encoding="utf-8")
    (tmp_path / "pkg" / "good.py").write_text('"""a `name` (b)"""\nRAW = r"\\ "\n', encoding="utf-8")
    sites = compile_warning_sites(tmp_path)
    assert [(p, n) for p, n, _ in sites] == [("pkg/bad.py", 1)]
    assert "invalid escape sequence" in sites[0][2]
