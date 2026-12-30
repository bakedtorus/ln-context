"""배경 색인 보강 — 악수는 채움을 안 기다린다 («배경 보강»).

:meth:`ServiceAssembly.open` 이 채움을 동기로 완주한 뒤 ``serve``
하므로 콜드 기동(실측 104초)이 MCP 악수 앞에 통째로 선다. 그 수리의 시험이고,
동시에 «``indexing`` 라벨의 관측 창이 배선에 없다»를 고친 것의 시험이다 — 정본이
정의만 해 둔 라벨이 여기서 처음으로 실제 상태가 된다.

과녁 여섯:

- **표면이 채우는 동안 열려 있다** — ``open`` 이 첫 묶음도 안 기다리고 돌아온다.
- **강등 라벨이 상태를 따라간다** — 빈 색인 ``unindexed`` → 차는 중 ``indexing``
  (경계 N이 커진다) → 완주 후 라벨 없음.
- **채움 중 등록이 공존한다** — 왕복이 정상이고 색인 편입도 되며, 그럼에도 **경계는
  안 뛴다**(방금 등록된 큰 번호를 «거기까지 봤다»로 읽지 않는다).
- **실패는 loud** — 임베더가 죽으면 조용한 «완주»가 아니라 사유가 응답 고지로 나온다.
- **거둠이 스레드를 남기지 않는다** — ``stop`` 이 유령 스레드를 안 남긴다.
- **두 꼴의 결과가 같다** — 동기 채움과 배경 채움이 같은 색인을 낸다.

★시험은 임베더의 문을 손으로 민다(:class:`SteppedEmbedder`) — 잠으로 타이밍을 재면
느린 기계에서 흔들린다. 문은 **보강 스레드에만** 걸린다(질의·등록은 안 막힌다).

★**«콜드»의 뜻이 갈렸다**: 색인이 저장소 옆 디렉터리에 살아 남으므로
같은 저장소를 다시 열면 화해가 «대조뿐»이라 임베더를 한 번도 안 부른다. 그래서 이
파일의 무대는 재료를 심은 뒤 **색인 디렉터리를 지운다**(:func:`_planted`) — 색인이
지워졌거나 세대가 갈린 첫 기동이 그 자리이고, 채우는 동안의 정직이 과녁이므로 그
자리를 세워야 한다. 웜 기동이 임베더를 안 부른다는 사실 자체는 마지막 시험이 본다.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List

from surface_stage import (
    CONCEPT,
    FakeEmbedder,
    SurfaceStage,
    before_the_body_cap,
    forget_index,
    notices_of,
    stage_settings,
)

from lncontext.body.body_context import BodyContext
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.corpus_reading import INDEXING, UNINDEXED
from lncontext.interface_text import (
    FILL_STOP_ERROR,
    INCOMPLETE_INDEX_BEHIND_NEWEST,
    NOTICE_INDEX_FILL_HALTED,
)
from lncontext.search.region_embedder import EmbeddingError
from lncontextservice.surface.background_fill import (
    FILL_THREAD_NAME,
    BackgroundIndexFill,
)

# 이 무대의 코퍼스 — 항목 15개 × 조각 일곱 = 묶음(48조각)이 셋 나온다. 묶음이
# 하나뿐이면 «차는 중»이라는 상태 자체가 존재하지 않아 이 시험이 성립하지 않는다.
CORPUS_ITEMS = 16  # 기본 세대 1 + 컨셉 15(세대 신설)
BODY_CHARS = 5_000
WAIT_SECONDS = 15.0


class SteppedEmbedder:
    """보강 스레드만 문 앞에 세우는 임베더 — 시험이 한 묶음씩 통과시킨다."""

    def __init__(self) -> None:
        self._inner = FakeEmbedder()
        self._arrived = threading.Semaphore(0)
        self._permit = threading.Semaphore(0)
        self._open = threading.Event()
        self.fill_fails = False
        self.calls = 0

    # ------------------------------------------------------- 임베더 계약

    def embed(self, texts: List[str]) -> List[List[float]]:
        if self._is_fill() and not self._open.is_set():
            self._arrived.release()
            self._permit.acquire()
        self.calls += 1
        if self._is_fill() and self.fill_fails:
            raise EmbeddingError("시험용 임베더 사망(보강 스레드)")
        return self._inner.embed(texts)

    # --------------------------------------------------------- 시험의 문

    def await_batch(self, timeout: float = WAIT_SECONDS) -> None:
        """보강이 다음 묶음의 문 앞에 설 때까지 기다린다."""
        assert self._arrived.acquire(timeout=timeout), "보강이 안 왔다"

    def let_one(self) -> None:
        """묶음 하나를 통과시킨다."""
        self._permit.release()

    def open_gate(self) -> None:
        """문을 열어 둔다 — 남은 묶음이 제 속도로 돈다."""
        self._open.set()
        self._permit.release(64)

    @staticmethod
    def _is_fill() -> bool:
        return threading.current_thread().name == FILL_THREAD_NAME


# ------------------------------------------------------------------ 잔손


def _body(order: int) -> str:
    """조각 일곱이 나오는 길이의 본문 — 낱말은 항목마다 다르다."""
    filler = " ".join(f"항목{order}낱말{piece}" for piece in range(8))
    text = filler
    while len(text) < BODY_CHARS:
        text = f"{text} {filler}"
    return text[:BODY_CHARS]


def _planted(tmp_path: Path, name: str = "vault.sqlite3") -> str:
    """항목 16개가 누운 저장소 — 동기 꼴로 심고, **색인은 지우고** 닫는다.

    무대가 기본 세대를 하나 세우므로 컨셉은 그보다 하나 적다. 색인을
    지우는 것이 이 무대의 «콜드»다(§모듈) — 안 지우면 다음 기동의 화해가 대조만
    하고 임베더를 안 불러 «차는 중»이라는 상태가 아예 존재하지 않는다.
    """
    path = str(tmp_path / name)
    stage = SurfaceStage(path)
    try:
        # 같은 stage 자식은 여덟까지라 여덟째부터는 첫 컨셉 아래로 단다 —
        # 세대에 한 자리를 남겨 «채움 중 등록»이 세대 아래에 선다.
        first = None
        # 조각 일곱의 본문은 본문 상한 이전에 쓴 저장소의 것이다.
        with before_the_body_cap():
            for order in range(CORPUS_ITEMS - 1):
                planted = stage.number_of(
                    f"컨셉 {order}", CONCEPT, None if order < 7 else first, body=_body(order)
                )
                first = planted if first is None else first
    finally:
        stage.close()
    forget_index(path)
    return path



def _recall(stage: SurfaceStage, query: str = "concept") -> Dict[str, Any]:
    answer = stage.read.retrieve_nodes({"query_text": query})
    assert answer["ok"], answer
    result: Dict[str, Any] = answer["result"]
    return result


def _boundary(result: Dict[str, Any]) -> int:
    """색인 경계 — 경계의 **칸 하나**가 유일한 자리다."""
    boundary = result["index_reach_no"]
    assert isinstance(boundary, int), result
    return boundary


# ------------------------------------------------------------------ 시험


def test_the_surface_answers_while_the_fill_is_still_running(
    tmp_path: Path,
) -> None:
    """열자마자 답한다 — 첫 묶음조차 안 기다린 채(악수가 채움 앞에 안 선다)."""
    embedder = SteppedEmbedder()
    stage = SurfaceStage(
        _planted(tmp_path), embedder=embedder, background_fill=True
    )
    try:
        embedder.await_batch()  # 보강은 아직 첫 묶음도 못 태웠는데
        assert stage.assembly.is_filling()
        answer = _recall(stage)  # 표면은 이미 답한다
        assert answer["population"] == CORPUS_ITEMS
        assert answer["degradation"] == UNINDEXED
        assert _boundary(answer) == 0
        embedder.open_gate()
        assert stage.assembly.await_filled(WAIT_SECONDS)
    finally:
        stage.close()


def test_the_degradation_label_follows_the_filling_index(
    tmp_path: Path,
) -> None:
    """빈 색인 → 차는 중(경계가 커진다) → 완주 후 라벨 소멸."""
    embedder = SteppedEmbedder()
    stage = SurfaceStage(
        _planted(tmp_path), embedder=embedder, background_fill=True
    )
    try:
        stage.write.declare_roles({"role_names": []})  # 색인의 찬 정도만 재도록 역할의 범위를 걷는다
        embedder.await_batch()
        embedder.let_one()  # 첫 묶음이 앉는다
        embedder.await_batch()
        filling = _recall(stage)
        assert filling["degradation"] == INDEXING
        first = _boundary(filling)
        assert 0 < first < stage.assembly.indexed() + CORPUS_ITEMS
        # 「색인은 N번까지만 찼다」는 이제 «전부가 아니다»의 사유 한 토큰이다.
        assert INCOMPLETE_INDEX_BEHIND_NEWEST in filling["incomplete_parts"]
        # «전부다»는 거짓일 때 칸째 빠진다(``_dense``) — 그 부재가 곧 부정이다.
        assert "is_everything_flag" not in filling

        embedder.let_one()  # 둘째 묶음
        embedder.await_batch()
        further = _recall(stage)
        assert further["degradation"] == INDEXING
        assert _boundary(further) > first  # 경계는 자란다

        embedder.open_gate()
        assert stage.assembly.await_filled(WAIT_SECONDS)
        done = _recall(stage)
        assert "degradation" not in done
        assert done["is_everything_flag"] is True
        assert stage.assembly.indexed() == CORPUS_ITEMS
        assert _boundary(done) == stage.assembly.indexed()
    finally:
        stage.close()


def test_a_registration_during_the_fill_lands_without_moving_the_boundary(
    tmp_path: Path,
) -> None:
    """채움 중 등록 — 왕복도 색인 편입도 정상이되 «본 경계»는 안 뛴다."""
    embedder = SteppedEmbedder()
    stage = SurfaceStage(
        _planted(tmp_path), embedder=embedder, background_fill=True
    )
    try:
        embedder.await_batch()
        embedder.let_one()
        embedder.await_batch()
        seated = stage.assembly.indexed()

        new_no = stage.number_of("채움 중에 등록한 항목", CONCEPT)

        assert stage.assembly.indexed() == seated + 1  # 동기 편입은 그대로
        found = _recall(stage, "채움 중에 등록한 항목")
        assert new_no in found["node_nos"]  # 방금 등록이 즉시 검색된다
        assert _boundary(found) < new_no  # 그래도 «그 번호까지 봤다»는 아니다
        assert found["degradation"] == INDEXING

        embedder.open_gate()
        assert stage.assembly.await_filled(WAIT_SECONDS)
        done = _recall(stage, "채움 중에 등록한 항목")
        assert "degradation" not in done
        assert _boundary(done) == new_no
        assert stage.assembly.indexed() == CORPUS_ITEMS + 1
    finally:
        stage.close()


def test_a_dead_embedder_during_the_fill_is_loud_on_the_surface(
    tmp_path: Path,
) -> None:
    """보강이 죽으면 조용한 «완주»가 아니라 **사유가 응답에 실린다**."""
    embedder = SteppedEmbedder()
    stage = SurfaceStage(
        _planted(tmp_path), embedder=embedder, background_fill=True
    )
    try:
        embedder.await_batch()
        embedder.let_one()  # 첫 묶음은 앉히고
        embedder.await_batch()
        embedder.fill_fails = True
        embedder.open_gate()  # 둘째 묶음에서 죽는다
        assert stage.assembly.await_filled(WAIT_SECONDS)

        failure = stage.assembly.fill_failure()
        assert failure is not None and "EmbeddingError" in failure
        answer = _recall(stage)
        assert answer["degradation"] == INDEXING  # 덜 찬 것은 사실이고
        # 왜 안 차는지가 함께 나온다 — 라벨은 «차는 중»과 «차다 멈췄다»를 못
        # 가르므로 그 차이는 고지의 종류와 사유 토큰이 나른다.
        halted = notices_of(answer, NOTICE_INDEX_FILL_HALTED)
        assert len(halted) == 1, answer
        assert halted[0]["fill_stop_reason_tag"] == FILL_STOP_ERROR
        assert "EmbeddingError" in halted[0]["detail"]
        assert halted[0]["boundary_no"] == _boundary(answer)
        assert stage.assembly.indexed() < CORPUS_ITEMS
    finally:
        stage.close()


def test_a_fill_that_cannot_even_start_leaves_the_reason_for_the_surface(
    tmp_path: Path,
) -> None:
    """**시작도 못 한** 실패(연결이 안 서는 등)도 표면 고지 재료에 남는다.

    채움 안의 실패는 :meth:`ItemCorpusIndexer.admit_many` 가 표식을 남기지만,
    그 앞(연결 열기)에서 죽으면 색인은 그 사건을 모른다 — 그때 표식을 마저
    남기는 것이 :meth:`BackgroundIndexFill._run` 의 몫이고, 안 남기면 recall이
    «unindexed»만 답하고 **왜**는 로그에만 산다.
    """
    indexer = ItemCorpusIndexer.beside(
        FakeEmbedder(),
        str(tmp_path / "embed_cache.sqlite3"),
        "fake-embedder|test",
        stage_settings().routing(),
    )

    def broken_context() -> BodyContext:
        raise RuntimeError("저장소가 안 열린다")

    filling = BackgroundIndexFill(indexer, broken_context)
    filling.start()
    assert filling.wait(WAIT_SECONDS)

    failure = filling.failure()
    assert failure is not None and "저장소가 안 열린다" in failure
    # 사유는 **닫힌 어휘의 토큰**이고 예외의 문면은 곁의 칸이다.
    assert indexer.fill_halt() == FILL_STOP_ERROR
    assert "저장소가 안 열린다" in indexer.fill_halt_detail()


def test_stop_reaps_the_fill_thread(tmp_path: Path) -> None:
    """거둠 — 유령 스레드를 안 남긴다(중간에 멈춰도 스레드는 거둬진다).

    ★``stop`` 은 **연 스레드에서** 부른다(읽기 연결이 그 스레드에 묶여 있다) —
    다른 스레드에서 부르면 sqlite가 그 자리에서 거절한다. 그래서 «거둠이 다음
    묶음까지만 기다린다»는 몫은 :meth:`ItemCorpusIndexer.admit_many` 의 거둠
    시험이 지고(`tests/body/test_corpus_fill_boundary.py`), 여기는 **스레드가
    남지 않는다**를 잰다.
    """
    embedder = SteppedEmbedder()
    stage = SurfaceStage(
        _planted(tmp_path), embedder=embedder, background_fill=True
    )
    embedder.await_batch()  # 보강이 도는 중에
    embedder.open_gate()
    stage.assembly.stop()  # 거둔다

    assert not stage.assembly.is_filling()
    alive = [thread.name for thread in threading.enumerate()]
    assert FILL_THREAD_NAME not in alive, alive


def test_both_fill_shapes_land_the_same_index(tmp_path: Path) -> None:
    """동기 꼴 ⊥ 배경 꼴 — «어떻게»만 다르고 결과는 같다."""
    path = _planted(tmp_path)

    synchronous = SurfaceStage(path)
    try:
        assert not synchronous.assembly.is_filling()
        expected = _recall(synchronous)
        seated = synchronous.assembly.indexed()
    finally:
        synchronous.close()

    background = SurfaceStage(path, background_fill=True)
    try:
        assert background.assembly.await_filled(WAIT_SECONDS)
        assert background.assembly.indexed() == seated == CORPUS_ITEMS
        answer = _recall(background)
        assert answer["node_nos"] == expected["node_nos"]
        assert "degradation" not in answer
        assert "degradation" not in expected
        assert _boundary(answer) == _boundary(expected)
        assert background.assembly.fill_failure() is None
    finally:
        background.close()


def test_a_synchronous_assembly_has_nothing_to_wait_for(
    tmp_path: Path,
) -> None:
    """동기 꼴의 «기다림»은 즉시 참이다 — 없는 스레드를 기다리지 않는다."""
    stage = SurfaceStage(_planted(tmp_path))
    try:
        assert stage.assembly.await_filled(0.0) is True
        assert stage.assembly.fill_failure() is None
    finally:
        stage.close()


def test_a_warm_start_never_calls_the_embedder(tmp_path: Path) -> None:
    """★색인이 살아 남으면 기동의 일은 **대조뿐**이다.

    앞의 시험들이 «채우는 동안»을 보려고 색인을 일부러 지우는 것과 짝이 되는
    자리다: 지우지 않으면 같은 저장소를 다시 열어도 임베더 왕복이 **0**이고,
    그래서 콜드 기동 104초가 구조로 사라진다.
    """
    path = str(tmp_path / "warm.sqlite3")
    first = SurfaceStage(path)
    try:
        with before_the_body_cap():
            for order in range(3):
                first.number_of(f"컨셉 {order}", CONCEPT, body=_body(order))
        seated = first.assembly.indexed()
    finally:
        first.close()

    embedder = FakeEmbedder()
    second = SurfaceStage(path, embedder=embedder)
    try:
        assert second.assembly.indexed() == seated
        assert embedder.calls == 0
    finally:
        second.close()
