"""install_outcome — 배선 한 자리에 «무엇을 했나·왜 안 했나» 한 벌.

★**안 한 것도 결과다**: 건너뜀(파일이 없다 · CLI가 없다)·무동작(이미 같다)·
보고만(다르다)은 전부 사람이 알아야 하는 사실이다. 이 값객체가 없으면 그 셋은
«아무 말도 안 나옴»으로 뭉개지고, 그때 설치기는 «돌긴 돌았는데 뭘 했는지 모르는»
도구가 된다(조용한 성공도 조용한 실패와 같은 병이다).

★**«상이»는 차이만이 아니라 다음 걸음도 싣는다**: 남의 손이 든 자리를 안 덮는
것이 이 설치기의 안전 장치지만, 차이만 찍고 끝내면 읽는 쪽은 «그대로 둔다»와
«다시 세운다» 둘 사이에 서서 그 둘을 한 번도 못 본다. 갈림을 사람에게 돌려주되
지울 자리는 **배선이 스스로 말한다** — 자리는 배선마다 다르므로 한 문장으로
뭉뚱그리면 그 문장이 짐작을 하게 된다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Tuple

from lninstallbase.config_verdict import (
    STATE_DIFFERENT,
    STATE_SAME,
    ConfigVerdict,
)
from lninstallbase.problem_report import MARK_DIFFERENT, MARK_FAILED, Problem

# 판정 셋 밖의 결과 어휘 — 「쓸 자리가 아예 없었다」와 「썼다」와 「못 했다」.
STATE_SKIPPED = "skipped"
STATE_WROTE = "wrote"
STATE_FAILED = "failed"

# «상이» 보고의 조치 줄 — 사람이 둔 값이라 지우지 말라는 것과, 설치기의 값을 원할 때 지울 자리를 함께 싣는다.
# ``{place}`` 는 판정을 낸 배선이 채운다.
CHOICE_TEMPLATE = (
    "do not delete it — tell the person what differs (the cause above); leaving it as it stands is a valid "
    "choice and nothing further is needed. Only if they want the installer's value: delete {place} and run the "
    "same command again"
)


def choice_line(place: str) -> str:
    """지울 자리 하나 → «상이»의 조치 줄."""
    return CHOICE_TEMPLATE.format(place=place)


@dataclass(frozen=True)
class InstallOutcome:
    """배선 한 자리의 결과 — 어디 · 상태 · 사유 · (있으면) 상세, 그리고 오류·경고면 원인과 조치.

    ``[failed]``·``[different]`` 상태는 *cause*·*action* 없이는 만들어지지 않는다 — 그 줄은
    :func:`~lninstallbase.problem_report.problem_lines` 한 자리가 찍는다. *warnings* 는 이 자리의 결과
    줄과 따로 오류 구획에 서는 WARNING 들이다.
    """

    where: str
    state: str
    why: str
    detail: Tuple[str, ...] = ()
    failed: bool = False
    cause: str = ""
    action: str = ""
    warnings: Tuple[Problem, ...] = ()
    # 실행 끝 매뉴얼 구획에 이 자리가 더하는 줄 — 결과도 오류도 아닌, 실행 뒤에 할 일이다.
    manual_lines: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.loud():
            self._head_problem()  # 원인·조치가 비면 여기서 거절된다

    # -------------------------------------------------------------- 생성

    @classmethod
    def skipped(cls, where: str, why: str) -> "InstallOutcome":
        """쓸 자리가 없었다 — 그래도 말한다(침묵으로 접지 않는다)."""
        return cls(where=where, state=STATE_SKIPPED, why=why)

    @classmethod
    def wrote(
        cls, where: str, why: str, detail: Tuple[str, ...] = ()
    ) -> "InstallOutcome":
        return cls(where=where, state=STATE_WROTE, why=why, detail=detail)

    @classmethod
    def unchanged(cls, where: str, why: str) -> "InstallOutcome":
        return cls(where=where, state=STATE_SAME, why=why)

    @classmethod
    def differing(
        cls, where: str, verdict: ConfigVerdict, place: str
    ) -> "InstallOutcome":
        """이미 있는데 다르다 — **덮지 않고** 차이(원인)와 다음 걸음(조치)을 함께 싣는다.

        ``place`` 는 «설치기의 값을 원하면 무엇을 지우나»의 정확한 자리다. 부르는 쪽이
        반드시 말해야 하는 인자로 둔 것은, 여기서 기본 문면을 발명하면 그 문면이
        모든 배선의 자리를 짐작하게 되기 때문이다.
        """
        differences = verdict.differences
        if not differences:
            cause = f"{place} differs from what this installer writes"
        elif len(differences) == 1:
            cause = differences[0]
        else:
            cause = f"{differences[0]} (and {len(differences) - 1} more difference(s), listed below)"
        return cls.different(
            where,
            "an entry is already there and differs from what was expected — it was not overwritten",
            cause=cause,
            action=choice_line(place),
            detail=differences,
        )

    @classmethod
    def different(
        cls, where: str, why: str, *, cause: str, action: str, detail: Tuple[str, ...] = ()
    ) -> "InstallOutcome":
        """«상이» — 원인과 조치를 부르는 쪽이 말한다."""
        return cls(where=where, state=STATE_DIFFERENT, why=why, detail=detail, cause=cause, action=action)

    @classmethod
    def failure(
        cls, where: str, why: str, detail: Tuple[str, ...] = (), *, cause: str, action: str,
    ) -> "InstallOutcome":
        return cls(
            where=where,
            state=STATE_FAILED,
            why=why,
            detail=detail,
            failed=True,
            cause=cause,
            action=action,
        )

    def with_warning(self, subject: str, *, cause: str, action: str) -> "InstallOutcome":
        """이 결과에 WARNING 하나를 더한 사본 — 결과 줄은 그대로이고 경고는 오류 구획에 선다."""
        warning = Problem.warning(subject, cause=cause, action=action)
        return replace(self, warnings=(*self.warnings, warning))

    def with_manual(self, lines: Tuple[str, ...]) -> "InstallOutcome":
        """이 결과에 매뉴얼 구획의 줄을 더한 사본 — 결과 줄과 오류 줄은 그대로다."""
        return replace(self, manual_lines=(*self.manual_lines, *lines))

    # -------------------------------------------------------------- 조회

    def _head_problem(self) -> Problem:
        mark = MARK_FAILED if self.failed or self.state == STATE_FAILED else MARK_DIFFERENT
        return Problem(mark, f"{self.where} — {self.why}", self.cause, self.action, self.detail,
                       mark == MARK_FAILED)

    def problems(self) -> Tuple[Problem, ...]:
        """오류 구획에 설 것 — 이 자리가 실패·상이면 그 머리 줄, 그리고 경고들."""
        head = (self._head_problem(),) if self.loud() else ()
        return (*head, *self.warnings)

    def result_lines(self) -> Tuple[str, ...]:
        """결과 구획에 설 것 — 정상으로 끝난 자리의 머리 줄과 상세. 실패·상이 자리는 없다(겹쳐 싣지 않는다)."""
        if self.loud():
            return ()
        head = f"[{self.state}] {self.where} — {self.why}"
        return (head,) + tuple(f"    {line}" for line in self.detail)

    def lines(self) -> Tuple[str, ...]:
        """결과 줄 뒤에 오류·경고 줄 — 구획을 가르지 않는 읽기(시험·한 자리 보고)를 위한 이어 붙임."""
        return (*self.result_lines(), *(line for problem in self.problems() for line in problem.lines()))

    def loud(self) -> bool:
        """사람이 반드시 눈으로 잡아야 하는가 — 실패와 «상이»가 그것이다."""
        return self.failed or self.state in (STATE_DIFFERENT, STATE_FAILED)
