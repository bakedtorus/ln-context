"""ItemCorpusIndexer — 검색 가능 현행의 벡터 색인.

:class:`~lncontext.body.corpus_seam.CorpusIndexer` 의 실구현이다 — 쓰기 층이 부르는
두 동사(``admit``/``retract``)의 계약은 시험이 고정했고, 여기서는 그 동사를 부품
위에 **조립**한다.

조립되는 셋:

- :class:`~lncontext.search.document_chunking.DocumentChunking` — 창 900자·겹침
  0.2(=180자). 문서 하나에 벡터 하나면 인코더가 **머리 ~900자만** 본다는 실측이
  이 부품의 존재 이유다.
- :class:`~lnsealedrecord.disk_region_index.DiskRegionIndex` — 저장소 옆에 사는
  조각 벡터 색인(행렬 파일·행 장부·라우팅 판). 키가 항목 번호
  라는 것이 이 층의 앎이고, 그 아래는 행 번호와 버킷만 안다.
- 임베더 — :class:`~lncontext.search.text_embedder.TextEmbedder` 모양 하나(이름이
  아니라 모양이 계약). 시험은 결정적 fake를, 실 배선은 ``MemoizingEmbedder`` +
  ollama transport를 넣는다(:mod:`~lncontext.body.corpus_assembly` 가 그 자리다).
  **여기서 HTTP를 부르지 않는다.**

★**색인은 프로세스 국소가 아니다**: 벡터는 저장소 옆의 float16 행렬
파일 한 벌에 살고 모든 프로세스가 그것을 메모리 매핑으로 읽는다. 그래서 기동마다
전량을 다시 임베드해 올리는 «콜드 채움»이 사라지고, 형제 프로세스가 눕힌 항목이
이 프로세스의 다음 질의에서 보인다. 기동에 남는 일은 **화해**뿐이다 — 장부에 없는
항목만 임베드해 덧붙이고, 검색 가능 현행에 없는 장부 행을 끈다.

★**시각을 색인에 싣지 않는다**: 0.3에서 시각의 진실은 **판 열**이고 스코프의 기간
축은 모집단(:class:`~lncontext.body.searchable_corpus.SearchableCorpus`)에서 이미
걸린다 — 색인이 시각의 사본을 들면 그 사본이 낡는다(«저장은 사건, 상태는 계산»).

★**철거는 stale 표식이 아니라 행을 끄는 것이다**: 0.3의 철거는 «후계가 그 자리의
정본으로 섰다»라 검색 표면의 자리 자체가 사라져야 한다(함께 검색되는
창이 대면에 물러난 것을 정본으로 제시한다).

★**색인은 파생 상태다** — 여기 실패해도 사건 열이 진실이고 색인은 언제든
재구축된다. 그러나 **조용히 접지 않는다**: 임베더의 예외는 그대로 올라가 op의
트랜잭션을 rollback 시키고(쓰기 경로), 읽기 경로에서는 부르는 쪽이 ``embedder_down``
으로 라벨한다.

★**편입에는 두 꼴이 있다 — 낱개(:meth:`admit`) ⊥ 전량(:meth:`admit_many`)**.
낱개는 «등록 한 건»의 꼴이라 왕복 하나가 곧 그 op의 비용
이지만, 화해가 여럿을 채울 때 항목마다 한 왕복이면 **비용이 항목 수에 비례한
왕복 수**가 된다(실측 왕복 고정비 ~165ms가 텍스트 계산비를 압도한다). 그래서 전량
꼴은 조각을 묶어 한 왕복으로 태우고 항목별로 나눠 앉힌다. 두 꼴이 같은 조각내기
(:meth:`pieces_of`)·같은 임베드텍스트(:meth:`embed_text`)를 쓰므로 **캐시 키가
갈리지 않는다** — 갈리면 웜 기동이 조용히 콜드가 된다.

★**전량 꼴은 배경에서 돌 수 있다**. 그러면 이 객체는 **스레드 둘 이상이
동시에 만지는 부품**이 된다: 보강 스레드가 :meth:`admit_many` 로 채우는 동안
라이터 스레드가 :meth:`admit`/:meth:`retract` 하고 읽기 스레드가 :meth:`search`/
:meth:`covered_through` 를 부른다. 그래서 이 객체는 **자기 락**을 소유하고(밖으로
새지 않음), 그 위에 규율 둘이 선다:

1. **번호순 계약은 «본 경계»다**. 보강이 도는 동안 :meth:`covered_through`
   는 «편입된 최대 번호»가 아니라 **보강이 아직 안 본 가장 작은 번호 직전**을
   답한다 — 안 그러면 보강이 훑는 중에 방금 등록된 큰 번호가 색인에 앉는 순간
   경계가 뛰어 «거기까지 다 봤다»는 거짓이 된다.
2. **살아있는 사건이 도는 보강을 이긴다**(:meth:`_claim`). 보강의 재료는 시작
   시점의 스냅샷이라, 그 뒤에 등록·철거된 번호를 보강이 나중에 앉히면 **철거된
   몸체가 되살아나거나 낡은 본문이 새 본문을 덮는다**.

★**중단은 «다 찼다»로 접히지 않는다**: 보강이 예외·거둠으로 끊기면
:meth:`fill_halt` 가 그 사유를 든 채 남고(경계는 그 자리에 멈춘 채) 부르는 쪽이
표면 고지로 싣는다.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import (
    AbstractSet,
    Callable,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from lncontext.interface_text import (
    FILL_STOP_ERROR,
    FILL_STOP_REASON_TOKENS,
    FILL_STOP_REQUESTED,
)
from lnsealedrecord.disk_region_index import DiskRegionIndex
from lnsealedrecord.document_chunk import DocumentChunk
from lncontext.body.node_index_pieces import node_index_pieces
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lncontext.search.document_chunking import DocumentChunking
from lncontext.search.embedding_prompts import document_embedding_text, query_embedding_text
from lncontext.search.lexical_index import LexicalIndex
from lncontext.search.index_form import IndexFormReader
from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.index_maintenance import IndexMaintenance
from lncontext.search.region_embedder import EmbeddingError
from lnsealedrecord.region_match import RegionMatch
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.routing_policy import RoutingPolicy
from lncontext.search.text_embedder import TextEmbedder

logger = logging.getLogger(__name__)

# 전량 편입의 한 왕복에 묶는 **조각 수** — 실측: 배치 48 = 10.0ms/텍스트 ↔ 단건 왕복 고정비
# ~165ms. 항목은 쪼개지 않으므로(한 항목의 조각은 한 왕복에 함께 간다) 실제 묶음은
# 이 수를 조금 넘을 수 있다 — 그 초과는 «가장 조각이 많은 항목 하나»가 상한이다.
FILL_BATCH_CHUNKS = 48


class ItemCorpusIndexer:
    """항목 번호를 키로 하는 디스크 벡터 색인 — 편입·철거·검색·경계·화해."""

    def __init__(
        self,
        embedder: TextEmbedder,
        index: DiskRegionIndex,
        chunking: Optional[DocumentChunking] = None,
        form_source: Optional[Callable[[], int]] = None,
        body_max_chars: int = BODY_MAX_CHARS_DEFAULT,
    ) -> None:
        self._embedder = embedder
        # The store's body limit: a body within it is one piece; the assembly that opened
        # the store read it from body_limit.json, and an indexer built without it has the unset default.
        self._body_max_chars = body_max_chars
        self._index = index
        # The legacy chunking: bodies past the store's body limit, and every node of a form-1 index.
        self._chunking = DocumentChunking() if chunking is None else chunking
        # The index's form: read from the form file beside the vectors unless one is given — the
        # installer's migration gives the form it builds.
        self._form_source: Callable[[], int] = (
            IndexFormReader(Path(index.directory_text())) if form_source is None else form_source
        )
        self._maintenance = IndexMaintenance(index)
        # 장부 셋의 락 — 이 객체가 **소유**한다(밖으로 새지 않음).
        # 임계구역은 최소다: 임베딩(HTTP)도 색인 I/O도 언제나 락 **밖**에서 돈다.
        self._lock = threading.Lock()
        # 도는 보강이 아직 «안 본» 번호들 — 경계가 그 앞을 넘지 않게 한다.
        self._pending: Set[int] = set()
        # 살아있는 사건이 가져간 번호들 — 도는 보강이 건드리면 안 되는 자리.
        self._superseded: Set[int] = set()
        # 보강이 완주하지 못한 사유(없으면 None) — 표면 고지의 재료.
        self._halt: Optional[str] = None
        self._halt_detail = ""
        # 낱말 색인 — 처음 쓰일 때 검색 가능 현행 전량으로 세우고, 그 뒤 살아 있는 편입·철거가 고친다.
        self._lexical = LexicalIndex()
        self._lexical_built = False
        # 세우기와 살아 있는 고침을 한 줄로 세운다 — 세우는 동안 온 편입·철거는 세운 뒤에 그 위로 적용된다.
        self._lexical_lock = threading.Lock()

    @classmethod
    def beside(
        cls,
        embedder: TextEmbedder,
        cache_path: str,
        generation: str,
        policy: RoutingPolicy,
        chunking: Optional[DocumentChunking] = None,
        form_source: Optional[Callable[[], int]] = None,
        body_max_chars: int = BODY_MAX_CHARS_DEFAULT,
    ) -> "ItemCorpusIndexer":
        """임베딩 캐시 **옆**의 색인 디렉터리 위에 한 벌을 세운다.

        *generation* 은 임베딩 캐시가 이미 쓰는 문자열(모델 · 색인 텍스트 형식)
        이고 디렉터리 이름은 그 지문이다 — 세대가 갈리면 디렉터리가 갈리므로 옛
        세대의 벡터가 새 세대의 답에 섞일 자리가 없다.
        """
        return cls(
            embedder,
            DiskRegionIndex(
                IndexLayout.beside(cache_path, generation), policy
            ),
            chunking,
            form_source,
            body_max_chars,
        )

    # ------------------------------------------------- CorpusIndexer 두 동사

    def admit(self, item_no: int, gist: str, body: str) -> int:
        """그 번호의 현행 본문을 편입하고 **선 조각 수**를 준다(마지막).

        등록·수정과 **같은 op 안에서** 불린다. 예약 때 만든 임베딩이 내용-주소
        캐시에 있으므로(마지막) 본문이 안 바뀌었으면 비용이 사실상 0이다 —
        그 캐시는 주입된 임베더가 소유한다.

        색인 텍스트 = **요지 + 본문**(잠정 국소 선택 — 재론 조건: 질의도 요지+
        본문이라 대칭이고[§4.1], 요지만·본문만의 회수율 차이가 측정되면 이 한
        줄을 고친다).

        ★**도는 보강보다 이 사건이 먼저다**: 앉히기 **전에** 그 번호를 가져와
        (:meth:`_claim`) 배경 보강의 낡은 스냅샷이 뒤늦게 덮지 못하게 한다.
        임베딩과 색인 쓰기는 락 밖에서 돈다.

        ★**돌려주는 수는 조각내기의 결과다** — 조각 수는 색인 꼴의 규칙(:meth:`pieces_of`)이 정하고, 꼴 2에서
        본문이 저장소의 본문 상한 이하인 node는 언제나 하나다. 판정은 여기서 하지 않는다.
        """
        with self._lock:
            self._claim(item_no)
        chunks = self.pieces_of(gist, body)
        vectors = self._embedder.embed([chunk.text() for chunk in chunks])
        pieces = self._index.admit(item_no, chunks, vectors)
        self._note(item_no, pieces)
        with self._lexical_lock:
            if self._lexical_built:
                self._lexical.admit(item_no, gist, body)
        return len(chunks)

    def admit_many(
        self,
        rows: Mapping[int, Tuple[str, str]],
        batch: int = FILL_BATCH_CHUNKS,
        keep_going: Optional[Callable[[], bool]] = None,
    ) -> int:
        """*rows*(번호 → 요지·본문) 전량을 **번호순**으로 편입하고 그 수를 준다.

        낱개 편입을 번호마다 부르는 것과 **결과가 같고** 다른 것은 왕복 수뿐이다
        — 조각을 *batch* 개쯤 모아 한 번에 태운다. 조각내기는 임베딩 전에 전부
        끝나므로(순수 문자열 연산) 왕복 안에 계산이 섞이지 않는다.

        번호순인 것이 계약이다 — :meth:`covered_through` 의 «N까지 봤다»가 그
        순서에 걸려 있다. 임베더가 죽으면 예외를 **그대로 올린다**:
        반쯤 찬 색인을 «다 찼다»로 접으면 그 뒤 recall이 조용히 적게 답한다.

        *keep_going* 은 **거둠 신호**다(배경 보강의 정지 — 묶음 사이에서만 본다).
        거짓을 답하면 그 자리에서 멈추고 «완주하지 못했다»를 :meth:`fill_halt` 에
        남긴다 — 멈춘 것을 «다 찼다»로 세지 않는다.

        돌려주는 수는 **실제로 색인에 앉은 항목 수**다(조각 0개인 항목·살아있는
        사건이 가져간 자리·거둠 뒤의 나머지는 빠진다).
        """
        if batch < 1:
            raise ValueError(
                f"batch size has to be 1 or more: {batch}"
            )
        planned = [
            (item_no, self.pieces_of(gist, body))
            for item_no, (gist, body) in sorted(rows.items())
        ]
        self._begin_fill(rows)
        admitted = 0
        try:
            for group in _grouped(planned, batch):
                if keep_going is not None and not keep_going():
                    self.halt_fill(FILL_STOP_REQUESTED)
                    return admitted
                admitted += self._admit_group(group)
        except BaseException as failure:
            self.halt_fill(
                FILL_STOP_ERROR, f"{type(failure).__name__}: {failure}"
            )
            raise
        self._end_fill()
        return admitted

    def retract(self, item_no: int) -> None:
        """그 번호를 검색 표면에서 철거한다 — 대체·삭제.

        철거는 «없앰»이 아니다: 구 노드는 삭제되지 않고 현행에 공존하며,
        사라지는 것은 검색 표면의 자리뿐이다(도달은 병립 간선·핀포인트·
        연결관계도로). 모르는 번호에 대해서는 조용한 no-op이다 — 색인은
        파생 상태라 «없던 것을 지웠다»가 오류가 아니다.

        ★**철거도 도는 보강을 이긴다**(:meth:`_claim`): 보강의 스냅샷에 든 번호가
        그 사이 물러났는데 보강이 나중에 앉히면 **철거된 몸체가 검색 표면에
        되살아난다**.
        """
        with self._lock:
            self._claim(item_no)
        self._index.retract(item_no)
        with self._lexical_lock:
            if self._lexical_built:
                self._lexical.retract(item_no)
        logger.debug(
            "index teardown — node %d (its place on the search "
            "surface only)",
            item_no,
        )

    # ------------------------------------------------------------------ 화해

    def reconcile(
        self,
        rows: Mapping[int, Tuple[str, str]],
        batch: int = FILL_BATCH_CHUNKS,
        keep_going: Optional[Callable[[], bool]] = None,
        retire_absent: bool = True,
    ) -> int:
        """장부와 검색 가능 현행을 대조해 **모자란 것만** 채운다.

        색인이 디스크에 살아 남으므로 기동에 남는 일은 «전량 다시 채우기»가 아니라
        이 대조다: 장부에 없는 항목만 임베드해 덧붙이고, 내용 지문이 현행 본문의
        조각과 다른 항목도 **없는 것으로 친다**. *retire_absent* 가 참이면 검색
        가능 현행에 없는 장부 행도 끈다(기동 화해의 꼴 — 형제가 눕힌 판을 뒤늦게
        들이는 따라잡기는 그 자리가 «전량»이 아니라서 끄지 않는다).

        돌려주는 수는 **실제로 앉은 항목 수**다.
        """
        recovery, _ = self._index.recovery_state()
        fingerprints = self._index.fingerprints()
        missing = {
            item_no: (gist, body)
            for item_no, (gist, body) in sorted(rows.items())
            if not self._matches(fingerprints.get(item_no), gist, body)
        }
        retired = self._retire_absent(rows) if retire_absent else 0
        logger.info(
            "index reconcile — of %d current nodes, %d are absent "
            "from the index or differ (retired %d)",
            len(rows),
            len(missing),
            retired,
        )
        admitted = self.admit_many(missing, batch=batch, keep_going=keep_going)
        with self._lock:
            halted = self._halt
        if retire_absent and halted is None:
            self._index.finish_recovery(recovery)
        return admitted

    def absorb(self, rows: Mapping[int, Tuple[str, str]]) -> int:
        """따라잡기의 꼴 — 그 번호들 중 **색인과 다른 것만** 낱개로 편입한다.

        기동 화해(:meth:`reconcile`)와 갈리는 자리가 둘이다:

        1. **장부를 통째로 안 훑는다** — 표면 진입마다 도는 자리라 지문 조회를 그
           번호들로 좁힌다.
        2. **화해 계획을 안 건드린다** — 배경 화해가 도는 중에도 불리므로, 계획을
           등록하면 «보강 둘이 겹쳤다»로 크게 멈춘다. 낱개 편입은 그 번호를
           :meth:`_claim` 으로 가져가므로 도는 화해와의 순서도 이미 정해져 있다.

        돌려주는 수는 실제로 앉힌 항목 수다(같으면 임베더를 안 부른다).
        """
        fingerprints = self._index.fingerprints(tuple(rows))
        taken = 0
        for item_no, (gist, body) in sorted(rows.items()):
            if self._matches(fingerprints.get(item_no), gist, body):
                # 벡터는 형제 프로세스가 이미 앉혔다 — 이 프로세스의 낱말 색인(메모리)만 고친다.
                with self._lexical_lock:
                    if self._lexical_built:
                        self._lexical.admit(item_no, gist, body)
                continue
            self.admit(item_no, gist, body)
            taken += 1
        return taken

    def differing(
        self, rows: Mapping[int, Tuple[str, str]]
    ) -> Dict[int, Tuple[str, str]]:
        """*rows* 가운데 이 색인의 장부 지문이 지금 규칙의 조각과 **다른** 것만(번호순).

        화해(:meth:`reconcile`)가 «모자란 것»을 고르는 셈과 같다 — 장부에 없거나 지문이 다르면 든다. 색인 꼴
        이행이 이것으로 바뀔 node를 세고 그것만 :meth:`admit_many` 에 넘긴다. 임베더를 부르지 않는다.
        """
        # 장부 전체를 한 번 읽는다 — 번호 묶음을 넘기면 저장소 크기만큼의 IN 목록이 된다.
        fingerprints = self._index.fingerprints()
        return {
            item_no: (gist, body)
            for item_no, (gist, body) in sorted(rows.items())
            if not self._matches(fingerprints.get(item_no), gist, body)
        }

    def maintenance(self) -> IndexMaintenance:
        """유지보수 방아쇠 — 배경 스레드가 편입·화해 뒤에 두드리는 문."""
        return self._maintenance

    # ------------------------------------------------------------------ 검색

    def search(
        self,
        query: str,
        breadth: ResultBreadth,
        allowed: Optional[AbstractSet[int]] = None,
    ) -> List[RegionMatch]:
        """*query* 의 히트 — 항목 단위로 접힌 채(순위 = 최고 조각) 폭만큼.

        *allowed* 는 **prefilter**된 모집단이다 — 색인이 뽑은 행을 코사인
        **전에** 그 집합으로 거르므로 스코프 밖 히트가 문턱 통과 수를 부풀리지
        않는다. ``None`` 이면 색인 전량이 후보다.

        빈 질의는 모델을 안 부르고 빈손이다. 문턱을 못 넘고 최소 보장으로 실린
        줄은 빠지지 않고 ``is_below_floor`` 라벨을 달고 나온다.
        """
        if not query:
            return []
        vector = self._embedder.embed([query_embedding_text(query)])[0]
        return self._index.search(vector, breadth, allowed)

    # ------------------------------------------------------------------ 경계

    def indexed_items(self) -> Set[int]:
        """벡터 색인에 든 항목 번호들 — 색인이 차는 동안 덮지 못한 번호를 셈하는 재료."""
        return self._index.live_items()

    def covered(self) -> int:
        """색인에 든 항목 수 — 콜드/차는 중 라벨의 재료(장부가 센다)."""
        return self._index.covered()

    def covered_through(self) -> int:
        """**본 경계** N — «N 이하는 다 봤다»(빈 색인이면 0).

        번호가 단조 발급이므로 이 수 하나가 «어디까지 찼나»를 말한다. 값의
        정의는 화해가 도는지에 따라 두 꼴이고, **둘 다 «다 봤다»의 진술**이다:

        - 화해가 안 도는 중: 살아 있는 **최대 번호**(장부가 센다).
        - 화해가 도는 중: 아직 **안 본 가장 작은 번호 직전**. 그 사이 등록된 큰
          번호가 색인에 앉아도 경계는 안 뛴다 — 뛰면 «그 사이 번호를 다 봤다»는
          거짓말이 된다(경계는 넘치는 쪽에서만 신뢰된다).
        """
        if self._index.recovery_state()[1]:
            return 0
        with self._lock:
            pending = min(self._pending) if self._pending else None
        if pending is not None:
            return max(0, pending - 1)
        return self._index.max_covered_item()

    def covers(self, item_no: int) -> bool:
        """그 번호가 지금 색인에 있나."""
        return self._index.covers(item_no)

    def fill_halt(self) -> Optional[str]:
        """화해가 완주하지 못한 **사유 토큰**(완주했거나 안 돌았으면 ``None``).

        표면이 이 값을 고지로 싣는다 — 중단을 침묵으로 두면 «색인이 왜 덜
        찼나»가 어디에서도 안 나온다. 다시 채우려면 화해를 다시
        돌려야 하고, 그 사실은 도구 설명이 나른다.
        """
        with self._lock:
            halted = self._halt
        if halted is not None:
            return halted
        return FILL_STOP_ERROR if self._index.recovery_state()[1] else None

    def fill_halt_detail(self) -> str:
        """중단이 예외였을 때의 ``ExceptionType: message`` — 아니면 빈 문자열.

        토큰과 갈라 두는 이유는 어휘 때문이다: 사유는 닫힌 어휘라 받는 쪽이
        분기할 수 있고, 예외의 문면은 닫히지 않아 분기의 재료가 못 된다.
        """
        with self._lock:
            detail = self._halt_detail
        if detail:
            return detail
        if self._index.recovery_state()[1]:
            return "Index corruption recovered; canonical replay is incomplete and will retry"
        return ""

    def recovery_state(self) -> Tuple[int, bool]:
        """The durable reset marker, shared by every process."""
        return self._index.recovery_state()

    def finish_recovery(self, expected: int) -> bool:
        """A complete canonical replay may acknowledge precisely this reset."""
        return self._index.finish_recovery(expected)

    # -------------------------------------------------------------- 이음새

    def pieces_of(self, gist: str, body: str) -> List[DocumentChunk]:
        """요지 *gist* 와 본문 *body* 를 **색인과 같은 규칙**으로 가른 조각들.

        전량 편입이 조각을 미리 세어야 묶음을 짤 수 있고 화해가 지문을 대조해야
        하는데, 그 규칙을 밖에서 다시 구현하면 캐시 키가 갈린다.
        규칙은 이 색인의 꼴이 고른다(:func:`~lncontext.body.node_index_pieces.node_index_pieces`):
        꼴 2에서 본문이 저장소의 본문 상한 이하인 node는 글 하나가 조각 하나다.
        """
        return node_index_pieces(self._form_source(), self.embed_text(gist, body), len(body), self._chunking,
                                 self._body_max_chars)

    def body_max_chars(self) -> int:
        """이 색인의 본문 상한 — 그 안의 본문은 꼴 2에서 조각 하나다."""
        return self._body_max_chars

    def with_form(self, form: int) -> "ItemCorpusIndexer":
        """같은 색인·임베더·legacy 조각내기에 꼴만 *form* 으로 고정한 형제 — 색인 꼴 이행이 쓴다."""
        return ItemCorpusIndexer(self._embedder, self._index, self._chunking, form_source=lambda: form,
                                 body_max_chars=self._body_max_chars)

    def lexical_index(self, rows: Callable[[], Mapping[int, Tuple[str, str]]]) -> LexicalIndex:
        """낱말 색인 — 처음 부를 때 *rows* (검색 가능 현행의 번호→(요지, 본문))로 세운다.

        세운 뒤의 편입·철거는 :meth:`admit`·:meth:`retract` 가 같은 번호로 고친다. 기동 화해는 저장소의 글을 바꾸지
        않으므로 고칠 것이 없다 — 이 색인은 벡터 색인이 아니라 저장소의 현행 글에서 세워진다.
        """
        with self._lexical_lock:
            if self._lexical_built:
                return self._lexical
            started = time.monotonic()
            current = rows()
            self._lexical.admit_all(current)
            self._lexical_built = True
            logger.info("lexical index built — %d current nodes in %.0f ms", len(current),
                        (time.monotonic() - started) * 1000)
        return self._lexical

    def standing_lexical_index(self) -> Optional[LexicalIndex]:
        """이미 선 낱말 색인 — 아직 안 섰으면 ``None`` 이고 세우지 않는다(턴 앞의 회상은 세우기를 못 기다린다)."""
        with self._lexical_lock:
            return self._lexical if self._lexical_built else None

    def index_form(self) -> int:
        """이 색인의 꼴 — 기동 로그가 «이행 대기»를 말하는 재료."""
        return self._form_source()

    @staticmethod
    def embed_text(gist: str, body: str) -> str:
        """색인·캐시 키가 되는 텍스트 = 요지와 본문을 문서 프롬프트로 싼 글.

        형식이 곧 캐시 세대의 절반이다(``EMBED_TEXT_FORMAT``) — 꼴은 :mod:`~lncontext.search.embedding_prompts`
        한 자리가 쥐고, 낱개·전량 두 꼴이 같이 부른다(잠정 국소 선택의 재론 조건은 :meth:`admit` 참조).
        """
        if not gist.strip() and not body.strip():
            return ""  # 빈 node는 프롬프트로 싸도 빈 node다 — 조각을 내지 않는다(node_index_pieces의 빈 글 규칙).
        return document_embedding_text(gist, body)

    def index_directory(self) -> str:
        """색인이 사는 자리 — 기동 로그가 싣는 한 문장의 재료."""
        return self._index.directory_text()

    def close(self) -> None:
        """모든 사용자가 끝난 뒤 색인 연결과 매핑을 최종 폐기한다."""
        self._index.close()

    # ------------------------------------------------------------------ 내부

    def _matches(
        self, stored: Optional[Tuple[str, ...]], gist: str, body: str
    ) -> bool:
        """장부의 지문 열이 현행 본문의 조각과 같은가 — 다르면 «없는 것»이다."""
        if stored is None:
            return False
        chunks = self.pieces_of(gist, body)
        if not chunks:
            # 조각이 0개인 항목은 색인에 자리가 없어야 한다 — 장부에 행이 남아
            # 있으면 그것이 어긋남이므로 «같지 않다»로 답해 편입 경로가 끄게 한다.
            return False
        return stored == tuple(chunk.content_hash() for chunk in chunks)

    def _retire_absent(self, rows: Mapping[int, Tuple[str, str]]) -> int:
        """검색 가능 현행에 없는 장부 행을 끈다 — 끈 항목 수를 준다."""
        retired = 0
        for item_no in sorted(self._index.live_items() - set(rows)):
            self.retract(item_no)
            retired += 1
        return retired

    def _admit_group(
        self, group: Sequence[Tuple[int, List[DocumentChunk]]]
    ) -> int:
        """한 묶음 = **임베딩 한 번** + 항목별 자리 앉히기.

        임베딩은 락 **밖**에서(왕복 하나가 읽기·쓰기를 막지 않게), «살아있는
        사건이 가져갔나»의 확인과 **앉히기**는 한 임계구역 안에서 한다 — 둘이
        갈리면 그 틈에 낀 살아있는 사건의 쓰기를 낡은 스냅샷이 덮는다(확인과
        쓰기 사이의 창이 곧 그 병이다).
        """
        texts = [chunk.text() for _, chunks in group for chunk in chunks]
        vectors = self._embedder.embed(texts)
        if len(vectors) != len(texts):
            raise EmbeddingError(
                f"batch admit: {len(texts)} chunks were sent and "
                f"{len(vectors)} vectors came back"
            )
        admitted = 0
        cursor = 0
        for item_no, chunks in group:
            taken = vectors[cursor:cursor + len(chunks)]
            cursor += len(chunks)
            with self._lock:
                self._pending.discard(item_no)
                if item_no in self._superseded:
                    logger.debug(
                        "fill skipped — node %d was claimed by a "
                        "live event",
                        item_no,
                    )
                    continue
                if self._note(item_no, self._index.admit(
                    item_no, chunks, taken
                )):
                    admitted += 1
        return admitted

    # ------------------------------------------------- 내부 — 화해 장부(락 안)

    def _begin_fill(self, rows: Mapping[int, Tuple[str, str]]) -> None:
        """화해 하나의 계획을 등록한다 — 경계가 그 계획을 앞지르지 않게.

        화해 둘이 겹치면 계획이 서로를 덮어 경계가 아무 말도 못 하게 되므로
        **loud raise** 한다. 중단된 화해 뒤의 재시도는 허용이다(그 자리를 다시
        채우는 것이 중단의 유일한 해소다).
        """
        with self._lock:
            if self._pending and self._halt is None:
                raise RuntimeError(
                    "a fill is already running "
                    f"({len(self._pending)} left). Two overlapping "
                    "fills overwrite each other's record of how far "
                    "they got."
                )
            if self._halt is not None:
                logger.info(
                    "restarting a halted fill — previous reason %r",
                    self._halt,
                )
            self._pending = set(rows)
            # ★가져간 표시는 여기서 **지우지 않는다**: 화해의 재료(rows)는 이
            # 등록보다 먼저 뜬 스냅샷이라, 그 틈에 낀 철거·등록의 표시를 지우면
            # 낡은 스냅샷이 물러난 몸체를 되살린다. 표시는 완주(_end_fill)에만
            # 접힌다.
            self._halt = None
            self._halt_detail = ""

    def _end_fill(self) -> None:
        """완주 — 계획을 접는다(경계가 다시 «살아 있는 최대 번호»가 된다)."""
        with self._lock:
            self._pending.clear()
            self._superseded.clear()

    def halt_fill(self, reason_tag: str, detail: str = "") -> None:
        """중단 — 사유를 든 채 계획을 **남긴다**(경계가 그 자리에 멈추게).

        계획을 접으면 경계가 «살아 있는 최대 번호»로 뛰어 안 본 자리를 봤다고
        말한다. 공개인 이유: 화해가 **시작도 못 한** 실패(연결이 안 서는 등)는 이
        객체가 모르는 사건인데, 그때도 «왜 색인이 비었나»가 표면에 실려야 한다.

        *reason_tag* 는 닫힌 어휘(:data:`~lncontext.interface_text.
        FILL_STOP_REASON_TOKENS`)이고, 예외의 문면은 *detail* 로 따로 간다.
        """
        if reason_tag not in FILL_STOP_REASON_TOKENS:
            raise ValueError(
                f"fill halt reason outside the vocabulary: {reason_tag!r} "
                f"— allowed reasons {FILL_STOP_REASON_TOKENS}"
            )
        with self._lock:
            self._halt = reason_tag
            self._halt_detail = detail
        logger.error(
            "index reconcile did not finish — %s %s (the index reaches "
            "number %d; past that word matching (BM25) answers)",
            reason_tag,
            detail,
            self.covered_through(),
        )

    def _claim(self, item_no: int) -> None:
        """살아있는 사건이 그 번호를 가져간다 — **락 안에서만** 부른다.

        그 자리를 계획에서 빼고 «보강은 건드리지 말 것»으로 표시한다. 표시는
        **무조건** 남긴다 — 계획에 있을 때만 남기면, 화해가 재료(rows 스냅샷)를
        뜬 뒤 계획을 등록하기 **전**의 틈에 낀 철거가 표시 없이 지나가 낡은
        스냅샷이 물러난 몸체를 되살린다. 살아있는 사건이 쓴 것이 언제나 스냅샷
        이상으로 새로우므로, 보강이 표시된 자리를 건너뛰는 것은 항상 안전하다.
        """
        self._pending.discard(item_no)
        self._superseded.add(item_no)

    @staticmethod
    def _note(item_no: int, pieces: int) -> bool:
        """편입 한 자리의 기록 — 두 꼴이 같은 셈을 쓰게(§모듈 «두 꼴»)."""
        if pieces == 0:
            # 빈 본문은 색인이 그 항목의 행을 끄므로 자리가 없다 — 조용히
            # «편입됨»으로 세지 않는다.
            logger.warning(
                "node %d produced 0 index chunks — are its summary "
                "and body empty? (not admitted)",
                item_no,
            )
            return False
        logger.debug(
            "index admit — node %d · %d chunks", item_no, pieces
        )
        return True

    @staticmethod
    def item_number_of(match: RegionMatch) -> int:
        """히트가 가리키는 항목 번호 — 키 규약을 읽는 쪽이 다시 짓지 않게.

        키를 짓는 자리와 읽는 자리가 갈리면 규약이 곧 둘이 된다.
        """
        return int(match.path())


def _grouped(
    planned: Sequence[Tuple[int, List[DocumentChunk]]], batch: int
) -> Iterator[List[Tuple[int, List[DocumentChunk]]]]:
    """항목들을 **조각 수 기준**으로 묶는다 — 항목은 쪼개지 않는다.

    묶음의 눈금이 항목이 아니라 조각인 이유: 왕복의 비용은 텍스트 수에 걸리고
    항목마다 조각 수가 다르다(1~수십). 항목을 쪼개지 않는 것은 앉히기가 항목
    단위 원자 교체이기 때문이다 — 쪼개면 반쪽 벡터를 들고 있어야 한다.
    조각이 0개인 항목도 묶음에 실려 나간다(그 자리에서 «편입 안 됨»으로 세도록).
    """
    group: List[Tuple[int, List[DocumentChunk]]] = []
    carried = 0
    for row in planned:
        group.append(row)
        carried += len(row[1])
        if carried >= batch:
            yield group
            group = []
            carried = 0
    if group:
        yield group
