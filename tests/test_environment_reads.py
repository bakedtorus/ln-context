"""프로세스 환경을 읽는 자리는 허용 목록뿐이다 — 나머지는 인자로 받는다.

**왜 이 시험이 있나.** ``os.environ`` 은 전역 상태다. 아무 모듈이나 그것을 읽으면
«이 프로세스가 무엇에 의존하는가»가 코드 전체로 흩어지고, 그 흩어짐은 (1) 무대를
하나 늘릴 때마다 «여기선 왜 안 뜨지»로 돌아오고 (2) 같은 이름을 두 자리에서 읽는
쌍둥이 구현을 낳는다(그 둘의 거절 문면 중 하나는 반드시 먼저 낡는다 — 실제로
그랬다) (3) 그 결정을 보는 시험이 프로세스 env 를 흔들게 만든다.

그래서 여기서 «환경을 읽는 파일» 집합을 **계산**하고, 그것이 아래 허용 목록과
**정확히** 같기를 요구한다. 목록에 이름을 더하는 것은 «이 자리는 축이 다르다»는
선언이며, 늘리려면 이 파일을 의도적으로 고쳐야 한다 — 즉 누군가 그 이유를 답해야
한다. 목록에서 사라지는 것(그 자리가 더는 env 를 안 읽는다)도 이 시험이 알린다.

허용 목록에 서는 자리와 그 이유:

- ``lncontextservice/surface/server_environment.py`` — **진입점이 경계를 읽는 그 한
  자리**. 값은 여기서 읽혀 인자로 흘러가고, 다른 무대(hermes ·
  :func:`~lnhermes.surface_registry.embed_host`)는 병립 구현을 두지 않고 이
  모듈의 함수를 부른다.
- ``lncontextservice/installer/codex_wiring.py`` — 읽기가 아니라 **자식 프로세스에
  물려주는 환경 사본**이다(``dict(os.environ)`` → ``subprocess`` 의 ``env=``).
  이 프로세스의 동작을 env 로 가르는 것이 아니라 남의 프로세스에 환경을 넘기는
  일이라 축이 다르다.
- ``lncontext/search/managed_embedding_runtime.py`` — 같은 축이다: 선택 기능의
  기동기가 ``ollama serve`` 자식에 환경 사본을 물려준다. 이 모듈을
  켜는 값 자체는 server_environment 가 읽어 인자로 흘린다.

계산은 순수 파이썬(``ast`` + ``pathlib``)이다 — 모듈을 실제로 import 하지 않으므로
부작용도 호스트 의존도 없고, 결과는 파일 내용만의 함수라 결정적이다. ★**문자열
grep 이 아니라 AST 인 이유**: 이 저장소의 모듈 도크는 «이 자리는 ``os.environ`` 을
안 읽는다» 같은 문장을 **설계 근거로** 싣는다. 문면을 세면 그 도크가 위반으로
잡혀, 설명을 지워야 시험이 도는 자리가 된다.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import FrozenSet, List, Set

SRC = Path(__file__).resolve().parents[1] / "src"

# 환경을 여는 이름 전량 — 읽기도 쓰기도 같은 전역 상태에 닿는다.
ENVIRONMENT_NAMES = frozenset(
    {"environ", "environb", "getenv", "putenv", "unsetenv"}
)

# 경계를 읽어도 되는 자리다. 이유는 모듈 도크나 그 줄의 주석이 나른다.
ALLOWED = frozenset(
    {
        "lncontextservice/surface/server_environment.py",
        # 설치기 진입점의 경계: 전체 설치와 모듈 설치가 환경을 한 번 읽어 걸음에 인자로 흘려보낸다.
        "lninstallbase/installer_environment.py",
        "lncontextservice/installer/codex_wiring.py",
        "lncontext/search/managed_embedding_runtime.py",
        # codex_wiring 과 같은 축이다: Git 자식 프로세스에 메시지 로캘을
        # 고정한(LC_ALL=C, LANGUAGE 지움) 환경 사본을 부를 때마다 떠서 넘긴다. 이
        # 프로세스의 동작을 env 로 가르는 읽기가 아니다.
        "lnportableio/git_checkout.py",
    }
)

def _touches_environment(path: Path) -> bool:
    """이 파일이 ``os.environ`` 류에 **코드로** 닿는가(도크 문면은 안 센다)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ENVIRONMENT_NAMES:
            value = node.value
            if isinstance(value, ast.Name) and value.id == "os":
                return True
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            if any(alias.name in ENVIRONMENT_NAMES for alias in node.names):
                return True
    return False


def _readers() -> Set[str]:
    return {
        path.relative_to(SRC).as_posix()
        for path in sorted(SRC.rglob("*.py"))
        if _touches_environment(path)
    }


def gate_faults(readers: Set[str], allowed: FrozenSet[str]) -> List[str]:
    """환경을 읽는 파일 집합을 허용 표에 대어 어긋남을 문장으로 낸다 — 비면 게이트가 선다."""
    faults: List[str] = []
    unexpected = sorted(readers - allowed)
    if unexpected:
        faults.append(
            "프로세스 환경을 읽는 자리가 늘었다:\n  " + "\n  ".join(unexpected)
            + "\n\n값은 진입점이 경계에서 한 번 읽어 **인자로** 흘려보낸다"
            " (lncontextservice/surface/server_environment.py). 그 자리가 아닌데 읽어야"
            " 할 이유가 있으면 이 파일의 ALLOWED 에 이유와 함께 더한다."
        )
    vanished = sorted(allowed - readers)
    if vanished:
        faults.append(
            "ALLOWED 에 적혔지만 이제 환경을 읽지 않는 파일:\n  " + "\n  ".join(vanished)
            + "\n\n그 자리가 경계를 떠났으면 목록에서도 뺀다 — 남겨 두면 이 목록이"
            " 사실이 아니라 소망이 된다."
        )
    return faults


def test_only_the_declared_places_read_the_process_environment() -> None:
    assert gate_faults(_readers(), ALLOWED) == []


def test_the_gate_names_a_new_reader_and_an_allowed_file_that_stopped_reading() -> None:
    # the gate's two refusals, made here on the computed sets — a file outside the table starts reading,
    # and a file in the table stops; each is named, and the real sets stay untouched.
    readers = _readers()
    grown = gate_faults(readers | {"lnnew/new_reader.py"}, ALLOWED)
    assert len(grown) == 1 and "lnnew/new_reader.py" in grown[0]
    stopped = sorted(ALLOWED)[0]
    vanished = gate_faults(readers - {stopped}, ALLOWED)
    assert len(vanished) == 1 and stopped in vanished[0] and "ALLOWED" in vanished[0]
