"""locations — «무엇으로·어디서 부르는가» 두 절대경로와 그것이 낳는 명령 한 줄.

배선의 값 중 기계마다 갈리는 것은 둘뿐이다: **인터프리터**와 **소스 뿌리**. 이
둘은 물어볼 것이 아니라 **지금 도는 프로세스가 이미 아는 것**이다 —
``sys.executable`` 이 인터프리터이고, 이 모듈의 ``__file__`` 이 소스 뿌리를
가리킨다. 사람에게 물으면 «어느 python이었더라»가 배선마다 조금씩 다르게 적히고,
그 다름은 나중에 «왜 저 세션에서만 안 뜨지»로만 드러난다.

★**``sys.executable`` 을 해소하지 않는다**(``resolve`` 금지): 링크를 따라가면
``…/bin/python3`` 이 ``…/bin/python3.13`` 이 되어 사람이 적어 둔 배선과 글자가
갈린다 — 같은 인터프리터인데 «상이»로 판정되는 것이 정확히 그 자리다. 부르는
쪽이 쥔 이름을 그대로 쓴다.

★**한 줄의 SSOT가 여기다**: 프로젝트 명령 문면을 조립하는 함수는 이 자리 하나이고,
설치기의 안내와 **부재 서버의 거절 문면**이 같은 것을 읽는다
(:func:`~lncontextservice.surface.mcp_server._no_such_surface`). 두 자리에서 각자 조립하면
그중 하나가 반드시 낡는다.
"""

from __future__ import annotations

from lninstallbase.installer_names import INSTALLER_MODULE, PROJECT_VERB
import logging
import shlex
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

# 부르는 쪽이 소스 뿌리를 알려 주는 이름 — 비설치 형태의 유일한 배선 조건.
SOURCE_PATH_NAME = "PYTHONPATH"

# 플러그인 설명서 스킬의 자리(소스 뿌리 안) — 프로젝트 층이 여기를 가리킨다.
# Python package data와 Hermes external skill directory가 같은 실물을 본다.
ONBOARDING_SKILL_RELATIVE = (
    Path("lncontext")
    / "skills"
    / "software-design"
    / "ln-context-plugin"
    / "SKILL.md"
)

# 플러그인 스킬 옆 references/ 의 주제 파일들 — «어느 stage 에 무엇을 담나»의 2단계 안내이고,
# SKILL.md 끝의 «Further guidance» 목록과 같아야 한다(시험이 지킨다). 다리 확인 걸음이 하나씩 본다.
SKILL_TOPIC_FILES: Tuple[str, ...] = (
    "writing-nodes.md",
    "changing-records.md",
    "shared-work.md",
    "generations.md",
    "what-not-to-store.md",
    "restore-and-recovery.md",
)

# 배포 매뉴얼은 ``README.md`` 하나다 — «어떻게 붙나»를 한 단락과 설치 명령으로 답하고, 배선을 묻는 자리가 가리킨다(hermes
# 부재 고지의 문패 — :func:`~lnhermes.project_founding.manual_pointer`). «어느 stage 에 무엇을 담나»는 스킬 옆 references 의
# 주제 파일이 나른다(위 :data:`SKILL_TOPIC_FILES`).
MANUAL_RELATIVE = Path("README.md")

# 설치물(wheel)이 README 를 싣는 자리 — 소스 뿌리 아래의 패키지 안이다.
# 소스 트리에는 이 디렉터리가 존재하지 않는다 — wheel 빌드
# (``setup.py``)가 저장소 뿌리의 README 를 빌드 출력에 복사해 만든다.
INSTALLED_RESOURCES_RELATIVE = Path("lncontext") / "resources"

# 체크아웃·tarball 의 판별은 **양성**이다: 소스 뿌리의 이름이 ``src`` 이고 그 옆에
# 이 패키지를 이름하는 ``pyproject.toml`` 이 있어야 체크아웃이다(tarball 도 그
# 파일을 담는다 — 배포 스크립트의 INCLUDE). 그 밖은 전부 설치물이고 매뉴얼은
# resources 에서 찾는다 — resources 가 통째로 빠진 불완전 설치에서 «디렉터리가
# 없으니 체크아웃»으로 접으면 site-packages 의 부모에 놓인 남의 README 를 고르는
# 길이 열린다. 부재는 소비자가 크게 말한다.
SOURCE_ROOT_NAME = "src"
PROJECT_DECLARATION_NAME = "pyproject.toml"
# 선언 파일의 ``[project].name`` 이 이 값이어야 우리 체크아웃이다 — 문자열 검색이
# 아니라 tomllib 로 읽는다(작은따옴표 표기를 놓치고 주석의 decoy 를
# 잡던 자리). 못 읽거나 다른 이름이면 체크아웃이 아니다.
PROJECT_NAME = "ln-context"


@dataclass(frozen=True)
class InstallerLocations:
    """이 기계의 자리 한 벌 — 인터프리터 · 소스 뿌리, 그리고 그 둘의 명령들."""

    interpreter: str
    source_root: str

    # -------------------------------------------------------------- 생성

    @classmethod
    def from_runtime(cls) -> "InstallerLocations":
        """지금 도는 프로세스에서 두 자리를 읽는다.

        ★**상대경로면 크게 멈춘다**: 배선에 적히는 값은 «어느 경로에서 불러도
        같은 것을 가리켜야» 하는데, 상대경로는 부르는 자리에 따라 다른 것을
        가리킨다. 그 배선은 옮겨 적힌 뒤 다른 기계에서 죽는다.
        """
        interpreter = sys.executable
        if not interpreter or not Path(interpreter).is_absolute():
            raise ValueError(
                "the interpreter has no absolute path — sys.executable is "
                f"{interpreter!r}. A wiring value has to point at the same "
                "thing from any working directory, so this stops here."
            )
        return cls(
            interpreter=interpreter,
            source_root=str(Path(__file__).resolve().parents[1]),
        )

    # -------------------------------------------------------------- 조회

    def project_command(self) -> str:
        """프로젝트 층의 트리거 한 줄 — **어느 경로에서든 복사-실행 가능**.

        인터프리터와 소스 뿌리가 절대경로로 박혀 있어 이 문자열 자체가 완결된
        명령이다. 설치기의 안내와 부재 서버의 거절이 이 한 줄을 그대로 싣는다.
        """
        return f"{self._prefix()} {PROJECT_VERB}"

    def global_command(self) -> str:
        """전역 층의 트리거 한 줄 — 재실행이 언제나 안전하다(멱등)."""
        return self._prefix()

    def onboarding_skill(self) -> str:
        """플러그인 설명서 스킬의 절대경로 — 프로젝트 다리의 정본."""
        return str(Path(self.source_root) / ONBOARDING_SKILL_RELATIVE)

    def skill_references(self) -> str:
        """플러그인 스킬 옆 references 디렉터리의 절대경로 — 온보딩 다리의 둘째 갈래가 가리킨다."""
        return str(Path(self.onboarding_skill()).parent / "references")

    def skill_topic_files(self) -> Tuple[Path, ...]:
        """그 디렉터리의 주제 파일들 — 다리 확인 걸음이 하나씩 있는지 본다."""
        return tuple(Path(self.skill_references()) / name for name in SKILL_TOPIC_FILES)

    def manual(self) -> str:
        """배선 매뉴얼(``README.md``)의 절대경로 — 붙는 법을 묻는 자리가 가리킨다.

        온보딩 다리와 나란한 한 함수다: 자리를 아는 것은 이 프로세스이고
        (소스 뿌리 · 위 도크), 그 자리를 문자열로 다시 적는 쪽마다 하나씩
        낡는다.
        """
        return self._document(MANUAL_RELATIVE)

    def is_source_checkout(self) -> bool:
        """체크아웃·tarball 인가 — ``src`` 옆의 ``pyproject.toml`` 이 이 패키지를 이름한다.

        선언 파일을 읽는 것은 «남의 프로젝트의 src 옆»을 우리 뿌리로 오인하지
        않기 위해서다. 읽지 못하면 체크아웃이 아니다 — 판별이 실패해도 설치물
        쪽으로 가고, 그때 매뉴얼 부재는 소비자가 크게 말한다.
        «읽지 못함»은 파일이 없거나 열리지 않음, UTF-8 이 아님, TOML 이 아님의 셋이다
        — UTF-8 이 아닌 선언이 UnicodeDecodeError 로 빠지던 갈래도 여기 든다.
        """
        root = Path(self.source_root)
        if root.name != SOURCE_ROOT_NAME:
            return False
        declaration = root.parent / PROJECT_DECLARATION_NAME
        try:
            document = tomllib.loads(read_text(declaration))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as unreadable:
            logger.debug("declaration unreadable, not a checkout — path=%s kind=%s why=declaration_unreadable",
                         declaration, type(unreadable).__name__)
            return False
        project = document.get("project")
        return isinstance(project, dict) and project.get("name") == PROJECT_NAME

    def is_installed_distribution(self) -> bool:
        """이 프로세스가 설치물(wheel)로 도는가 — 체크아웃이 아닌 전부다.

        판별은 resources 의 존재가 아니라 체크아웃의 **부재**다: resources 가
        빠진 불완전 설치도 설치물이고, 그 매뉴얼 자리는 비어 있다고 답한다.
        """
        return not self.is_source_checkout()

    def _document(self, relative: Path) -> str:
        """매뉴얼 한 장의 자리 — 형태가 정하고, 파일 존재는 검사하지 않는다.

        설치물이면 패키지 안 resources, 아니면 소스 뿌리의 부모(체크아웃·tarball
        의 뿌리)다. 존재 검사를 여기 두지 않는 이유는 두 호출이 서로 다른
        형태를 답하는 일이 없어야 하기 때문이다 — 비었는지는 소비자가 판정해
        크게 말한다.
        """
        if self.is_installed_distribution():
            return str(
                Path(self.source_root) / INSTALLED_RESOURCES_RELATIVE / relative
            )
        return str(Path(self.source_root).parent / relative)

    def _prefix(self) -> str:
        """안내 한 줄의 앞머리 — 그 기계의 셸에서 그대로 실행되는 꼴.

        Windows 는 PowerShell 호출 연산자와 작은따옴표 인용, ``-X utf8`` 이다. 소스
        체크아웃은 경로를 파이썬 코드에 끼우지 않고 별도 인자로 넘겨 ``runpy`` 전에
        소비한다 — Windows PowerShell 5.1 의 argv 전달이 ``-c`` 안의 큰따옴표를 잃기
        때문이다. POSIX 는 기존 꼴에 소스 뿌리와 인터프리터를 ``shlex.quote`` 로 인용한다.
        """
        if sys.platform == "win32":
            argv = [self.interpreter, "-X", "utf8"]
            if self.is_installed_distribution():
                argv.extend(("-m", INSTALLER_MODULE))
            else:
                # Pass the path as data: embedding repr(path) in -c loses its
                # double quotes in Windows PowerShell's legacy argv marshalling.
                # Consume it before runpy so installer arguments stay unchanged.
                bootstrap = (
                    "import runpy,sys;"
                    "sys.path.insert(0,sys.argv.pop(1));"
                    f"runpy.run_module({INSTALLER_MODULE!r},run_name='__main__',alter_sys=True)"
                )
                argv.extend(("-c", bootstrap, self.source_root))
            return "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in argv)
        return (
            f"{SOURCE_PATH_NAME}={shlex.quote(self.source_root)} "
            f"{shlex.quote(self.interpreter)} -m {INSTALLER_MODULE}"
        )
