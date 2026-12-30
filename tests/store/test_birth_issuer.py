"""BirthIssuer 공개 계약 — 나노초 시각 발급·동률 해소·재시작 안전.

발급기의 공개 행동(issue)만으로 시험한다(테스트 SSOT). **시각·monotonic은 주입**
이라 결정적이고, 재시작 바닥은 ``store_floor``(눕은 최대) 하나가 준다.

★계약이 2026-07-28에 복원됐다(사용자 원안): 발급값은 *"고정 시간점 + monotonic
경과"*의 **나노초 시각**이고 **겹치면 +1**이다. 옛 구현은 *"시작만 now 초로 하고
그냥 +1"*이라, 초당 한 건을 넘기면 카운터가 시각을 앞질러 재시작 바닥이
무의미해졌다.

★그리고 2026-08-04에 **하한이 둘**이 됐다 — 절전으로 monotonic이
멈추면 벽시계가, NTP가 되감기면 monotonic 투영이 막는다. 두 시계 모두 주입이라
절전·되감김을 결정적으로 재현한다.
"""

import threading
from typing import Callable, List, Optional

from lncontext.store.birth import Birth
from lncontext.store.birth_issuer import BirthIssuer


class _Stopwatch:
    """주입용 시계 — 시험이 경과를 직접 굴린다(결정적).

    monotonic으로도 벽시계로도 쓴다. 벽시계 역할일 땐 ``set``으로 임의 시각에
    옮겨(되감김 포함) 놓을 수 있다.
    """

    def __init__(self, start: int = 0) -> None:
        self._value = start

    def __call__(self) -> int:
        return self._value

    def advance(self, ns: int) -> None:
        self._value += ns

    def set(self, ns: int) -> None:
        self._value = ns


def _issuer(
    now_ns: int = 1_000_000,
    monotonic: Optional[Callable[[], int]] = None,
    store_floor: Optional[int] = None,
    wall: Optional[Callable[[], int]] = None,
) -> BirthIssuer:
    return BirthIssuer(
        wall_ns=wall or (lambda: now_ns),
        monotonic_ns=monotonic or _Stopwatch(),
        store_floor=store_floor,
    )


def test_issue_is_monotonic_within_process() -> None:
    issuer = _issuer()
    assert issuer.issue() < issuer.issue()


def test_successive_births_are_distinct() -> None:
    issuer = _issuer()
    assert len({issuer.issue(), issuer.issue(), issuer.issue()}) == 3


def test_같은_나노초에_겹치면_1씩_올라간다() -> None:
    # 시계가 멈춰 있어도(같은 ns) 전순서가 깨지지 않는다 — 동률 해소.
    issuer = _issuer(now_ns=5_000)
    assert issuer.issue() == Birth(5_000)
    assert issuer.issue() == Birth(5_001)


def test_발급값은_경과한_나노초_시각이다() -> None:
    # 고정 시간점 + monotonic 경과. 카운트가 아니라 *시각*이 값이다.
    watch = _Stopwatch()
    issuer = _issuer(now_ns=5_000, monotonic=watch)
    watch.advance(700)
    assert issuer.issue() == Birth(5_700)


def test_경과가_동률_보정을_추월한다() -> None:
    # 멈춘 시계에서 +1로 오르다가, 시간이 흐르면 시각이 다시 값을 준다.
    watch = _Stopwatch()
    issuer = _issuer(now_ns=5_000, monotonic=watch)
    issuer.issue()          # 5_000
    issuer.issue()          # 5_001 (동률 보정)
    watch.advance(10_000)
    assert issuer.issue() == Birth(15_000)


def test_프로세스_안에서는_벽시계_되감김과_무관하다() -> None:
    # 절대 시각은 시작 때 한 번만 읽으므로, 도는 동안 NTP가 되감겨도
    # 발급은 monotonic 경과만 따른다(주입된 시계가 그것을 증명한다).
    watch = _Stopwatch()
    issuer = _issuer(now_ns=9_000, monotonic=watch)
    first = issuer.issue()
    watch.advance(1)
    assert first < issuer.issue()


def test_되감긴_시계에서도_바닥이_단조를_지킨다() -> None:
    # 재시작 시 시각이 되감겨도(NTP) **눕은 최대**가 바닥이라 앞으로만 간다.
    before = _issuer(now_ns=1_000).issue()
    after = _issuer(now_ns=500, store_floor=1_000).issue()
    assert before < after


def test_바닥의_진실은_눕은_최대_하나다() -> None:
    # ★옛 구현은 `meta` 행에 마지막 발급 서수를 따로 두고 바닥을
    # max(persisted, store_floor)로 잡았다 — 그 정수는 store_floor의 덜 정확한
    # 사본이었다(차이 = 발급했지만 안 누운 번호 = 그 레코드도 유실 = 무해).
    # 이제 바닥의 진실은 열 하나다.
    issued = _issuer(now_ns=10, store_floor=80).issue()
    assert Birth(80) < issued


def test_앞선_시각만으로도_겹침이_없다() -> None:
    # 바닥이 없어도(빈 vault) 앞선 시각이 겹침을 막는다.
    early = _issuer(now_ns=1_000).issue()
    late = _issuer(now_ns=5_000).issue()
    assert early < late


def test_절전으로_monotonic이_멈추면_벽시계가_하한이_된다() -> None:
    # ★기계 절전 중 mach_absolute_time은 안 흐른다. monotonic만
    # 보면 발급이 벽시계보다 뒤처져(실측 12.7시간) 원장 dedup이 skip한다.
    # 벽시계가 둘째 하한이므로 발급은 절전을 건너뛴 시각을 따른다.
    watch = _Stopwatch()
    wall = _Stopwatch(5_000)
    issuer = _issuer(monotonic=watch, wall=wall)
    assert issuer.issue() == Birth(5_000)
    wall.advance(12 * 3_600 * 1_000_000_000)   # monotonic은 정지한 채 12시간
    assert issuer.issue() == Birth(wall())


def test_벽시계가_되감겨도_발급은_안_내려간다() -> None:
    # ★NTP 되감김에선 monotonic 투영이 이겨 벽시계가 무시된다
    # (원안 보존). 되감긴 뒤에도 값은 앞으로만 간다.
    watch = _Stopwatch()
    wall = _Stopwatch(9_000)
    issuer = _issuer(monotonic=watch, wall=wall)
    first = issuer.issue()
    watch.advance(1_000)
    wall.set(1_000)                             # 벽시계 후퇴
    later = issuer.issue()
    assert later == Birth(10_000)               # 고정점 9_000 + 경과 1_000
    assert first < later


def test_두_시계가_다_멈춰도_동률은_1씩_오른다() -> None:
    # ★하한이 둘이 돼도 동률 보정·바닥은 그대로다.
    watch = _Stopwatch()
    wall = _Stopwatch(7_000)
    issuer = _issuer(monotonic=watch, wall=wall)
    assert issuer.issue() == Birth(7_000)
    assert issuer.issue() == Birth(7_001)


def test_바닥은_두_시계보다도_먼저다() -> None:
    # 두 시계가 다 뒤처져 있어도(재시작 + 되감김) 눕은 최대가 재사용을 막는다.
    issuer = _issuer(
        monotonic=_Stopwatch(), wall=_Stopwatch(500), store_floor=9_000
    )
    assert issuer.issue() == Birth(9_001)


def test_concurrent_issue_gives_distinct_births() -> None:
    # atomic 발급(락) 증명 — 50 스레드 동시 발급이 겹치지 않는다.
    issuer = _issuer(now_ns=0)
    out: List[Birth] = []
    guard = threading.Lock()

    def worker() -> None:
        birth = issuer.issue()
        with guard:
            out.append(birth)

    threads = [threading.Thread(target=worker) for _ in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(out)) == 50
