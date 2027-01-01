"""표면 층 시험의 무대 — 실 조립·실 sqlite·실 색인·결정적 임베더.

바꾸는 것은 **임베더 하나**뿐이다. 나머지는 전부 실물이다: 실 파일 저장소, 실
라이터 스레드(큐), 실 색인, 실 뷰, 실 표면. 그래야 이 층의 시험이 «표면 e2e»가
된다 — op을 직접 ``apply`` 하지 않고 요청 dict를 넣어 응답 dict를 받는다.

★**임시 파일이지 «:memory:» 가 아니다**: 조립이 연결을 둘(읽기 ⊥ 라이터) 열므로
메모리 DB면 서로 다른 두 저장소가 된다. 조립이 그 사실을 loud로 거절하고, 이
무대는 그 거절을 존중해 파일을 쓴다.

시계는 주입이다. 부를 때마다 1초씩 흐르되(판·사건의 시각이 안 겹치게)
:meth:`SurfaceStage.advance` 로 크게 건너뛸 수 있다 — 만료 창을 넘기는 무대가
그 건너뜀 위에 선다.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
import re
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from concept_sentence import concept_verb_parts
from fake_embedding_text import content_of_embedding_text
from lncontextservice.confrontation_policy import POLICY_FILE_NAME as CONFRONTATION_POLICY_FILE_NAME
from lncontext.body.stage_definition import StageDefinition
from lncontext.body import product_stage_ids as ids
from lncontext.body.register_op import RegisterOp
from lncontext.body.register_request import RegisterRequest
from lncontext.body.reserve_op import ReserveOp
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import ROOT_NODE_NO, TOOL_CREATE_DRAFT, TOOL_MODIFY_AND_COMMIT_DRAFT, VERDICT_DONE
from lnsealedrecord.index_layout import INDEX_DIRECTORY_NAME
from lncontext.search.region_embedder import EmbeddingError
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontextservice.surface.call_attribution import main_session_of
from lncontextservice.surface.response_wire import register_dict, surface_rejection_dict, write_rejection_dict
from lncontextservice.surface.revision_caller import revision_caller_key
from lncontextservice.surface.stage_name_doors import StageNameDoors
from lncontextservice.surface.structured_draft_doors import StructuredStoreProbe
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import answered, refused, with_notices
from lncontextservice.surface.surface_settings import SurfaceSettings
from lncontextservice.surface.write_surface import WriteSurface

# 사슬 어휘(기본 사슬) — 시험이 어휘를 손으로 베끼지 않게 이름을 준다.
GENERATION = "generation"
STOREHOUSE = "idea"  # 기본 표에 내장된 창고 갈래(뿌리에서 작업 갈래와 나란히)
CONCEPT = "concept"
STRUCTURE = "structure"
BEHAVIOUR = "behaviour"
IMPLEMENTATION = "implementation"
INTEGRATION = "integration"
REFLECTION = "reflection"

FAKE_WINDOW = 900
FAKE_DIMENSION = 32

_COMMIT_DOORS = (
    "commit_draft",
    "modify_and_commit_draft",
    "commit_draft_as_verdict",
    "modify_and_commit_draft_as_verdict",
)
_INDEX_NUMBER = re.compile(r"^(\d+)")
# 사슬을 열어 두는 확정 문 — 열린 reflection 의 결정 관련도를 받는 둘이다.
_OPEN_COMMIT_DOORS = ("commit_draft", "modify_and_commit_draft")


@contextmanager
def before_the_body_cap() -> Iterator[None]:
    """초안 본문 상한 이전에 쓴 저장소를 심는 동안만 상한을 연다.

    규칙 뒤에는 저장소의 본문 상한을 넘는 본문을 표면으로 쓸 수 없지만, 규칙 전에 쓴 저장소에는 그런 node가
    있다. 색인 채움·큰 보고서·큰 백업처럼 그런 저장소를 전제로 하는 시험만 준비 단계에서 이 잔손을
    쓰고, 재는 단계는 상한이 선 표면 그대로다. 표면이 형식을 짓는 함수를 body_text 상한만 뺀 사본을 내는 것으로
    잠시 갈아 끼운다.
    """
    from dataclasses import replace

    import lncontextservice.surface.write_surface as write_surface
    from lncontextservice.surface.request_shape import RequestShape
    from lncontextservice.surface.write_shapes import DraftTextShapes

    def lifted(shape: RequestShape) -> RequestShape:
        fields = [
            replace(item, max_chars=None) if item.name == "body_text" else item
            for item in shape._fields  # noqa: SLF001 — the stage rebuilds the declaration it lifts
        ]
        return RequestShape(shape._surface, fields)  # noqa: SLF001

    saved = write_surface.draft_text_shapes

    def uncapped(body_max_chars: int) -> DraftTextShapes:
        capped = saved(body_max_chars)
        return DraftTextShapes(
            body_max_chars,
            lifted(capped.create_draft),
            lifted(capped.modify_and_commit_draft),
            lifted(capped.modify_and_commit_draft_as_verdict),
        )

    write_surface.draft_text_shapes = uncapped  # type: ignore[assignment]
    try:
        yield
    finally:
        write_surface.draft_text_shapes = saved  # type: ignore[assignment]


class AnsweringWrite:
    """쓰기 표면을 감싸 리뷰어 초안의 필수 답을 채우는 쓰는 이를 연기한다.

    확정은 대면 번호의 관계 답을 받지 않는다. 리뷰어 초안이 실은 상류 concept
    (``decision_fit_nos``)만은 답해야 하므로, 시험이 주지 않은 번호를 ``fits`` 로 채운다. 열린
    reflection 의 결정 관련도는 시험이 주지 않았으면 ``outside_decision`` 이다. 그 답 누락의 거절을
    재는 시험은 감싸지 않은 ``assembly.write`` 를 쓴다.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._concepts: Dict[int, set[int]] = {}

    def __getattr__(self, name: str) -> Any:
        if name in _COMMIT_DOORS:
            return lambda payload: self._commit(name, payload)
        return getattr(self._inner, name)

    def create_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        opened: Dict[str, Any] = self._inner.create_draft(payload)
        if opened.get("ok"):
            result = opened["result"]
            concepts = result.get("similarity_report", {}).get("decision_fit_nos", [])
            self._concepts[int(result["draft_no"])] = {
                int(found.group(1)) for found in (_INDEX_NUMBER.match(str(one)) for one in concepts) if found
            }
        return opened

    def _commit(self, door: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
        sent = dict(payload)
        draft_no = sent.get("draft_no")
        concepts = self._concepts.get(draft_no, set()) if isinstance(draft_no, int) else set()
        given_fit = sent.get("decision_fit_by_no")
        if concepts and (given_fit is None or isinstance(given_fit, Mapping)):
            fits = {str(one): "fits" for one in sorted(concepts)}
            fits.update({str(key): value for key, value in (given_fit or {}).items()})
            sent["decision_fit_by_no"] = fits
        # 열린 reflection 의 결정 관련도 — 시험이 주지 않았으면 «결정 밖»으로 답한다. verdict 문은 받지 않는다.
        if concepts and door in _OPEN_COMMIT_DOORS and "decision_relevance_tag" not in sent:
            sent["decision_relevance_tag"] = "outside_decision"
        answered_response: Dict[str, Any] = getattr(self._inner, door)(sent)
        self._remember_reshown(draft_no, answered_response)
        return answered_response

    def _remember_reshown(self, draft_no: Any, response: Mapping[str, Any]) -> None:
        """다른 수명이 연 초안은 상류 concept을 모른다 — 적합 답 누락 거절이 그 번호를 알린다."""
        if response.get("ok") or not isinstance(draft_no, int):
            return
        for fault in response.get("rejection", {}).get("faults", []):
            if fault.get("reason_tag") == "decision_fit_unanswered":
                self._concepts.setdefault(draft_no, set()).update(
                    int(one) for one in fault.get("expected", [])
                )


class FakeEmbedder:
    """낱말 가방 임베더 — 앞 900자만 본다(인코더의 창을 흉내낸다).

    ``fails`` 를 세우면 실 부품과 **같은 예외**로 죽는다 — 시험이 잡는 것이
    실제로 잡히는 것과 같아야 한다.
    """

    def __init__(self) -> None:
        self.fails = False
        self.calls = 0

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.calls += 1
        if self.fails:
            raise EmbeddingError("시험용 임베더 사망")
        return [self._vector(text) for text in texts]

    @staticmethod
    def _vector(text: str) -> List[float]:
        vector = [0.0] * FAKE_DIMENSION
        # 프롬프트 틀을 걷은 글만 센다 — 틀의 낱말이 모든 글의 공통어가 되지 않게.
        for word in content_of_embedding_text(text)[:FAKE_WINDOW].split():
            digest = hashlib.sha256(word.encode("utf-8")).hexdigest()[:8]
            vector[int(digest, 16) % FAKE_DIMENSION] += 1.0
        if not any(vector):  # 빈 텍스트 — 영벡터는 계승 규율상 금지다.
            vector[0] = 1.0
        return vector


def changelog_rows(result: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """시간순 목록의 행 전부 — 사슬로 묶여 온 것을 시각 역순 하나로 편다."""
    rows = [row for group in result["groups"] for row in group["rows"]]
    return sorted(rows, key=lambda row: str(row["at_time"]), reverse=True)


def index_nos(indexes: Any) -> List[int]:
    """node 인덱스 배열(«21o»·«22v»·«23») → 번호들 — 받은 차례 그대로.

    꼴이 어긋나면 크게 죽는다: 인덱스는 번호 뒤에 상태 글자가 많아야 하나 붙는 문자열이다.
    """
    assert isinstance(indexes, list), indexes
    numbers: List[int] = []
    for one in indexes:
        matched = re.fullmatch(r"(\d+)([a-z]?)", one)
        assert matched is not None, f"not a node index: {one!r}"
        numbers.append(int(matched.group(1)))
    return numbers


def notices_of(
    response: Mapping[str, Any], kind: str
) -> Tuple[Dict[str, Any], ...]:
    """봉투가 실은 **그 종류**의 고지들 — 없으면 빈 튜플.

    고지는 이제 문장이 아니라 ``{"kind_tag": …, …값}`` 이라, 시험이 문면을
    이어 붙여 낱말을 찾는 대신 종류로 고르고 값을 그대로 본다.
    """
    return tuple(
        one
        for one in response.get("notices", ())
        if one["kind_tag"] == kind
    )


def one_notice(response: Mapping[str, Any], kind: str) -> Dict[str, Any]:
    """그 종류의 고지가 **정확히 하나** 실렸다 — 아니면 그 자리에서 선다."""
    found = notices_of(response, kind)
    assert len(found) == 1, response
    return found[0]


def forget_index(database_path: str) -> None:
    """그 저장소 옆의 색인 디렉터리를 지운다 — «콜드 기동»의 무대.

    색인이 파일로 살아 남으므로 «같은 저장소를 다시 열었다»는 이제 **웜**이다
    (화해가 대조만 하고 임베더를 안 부른다). 채우는 동안의 정직·묶음 왕복처럼
    «채우는 일 자체»가 과녁인 시험은 이 한 줄로 콜드 자리를 세운다 — 색인은 파생
    상태라 지워도 화해가 처음부터 채운다.
    """
    shutil.rmtree(
        Path(database_path).resolve().parent / INDEX_DIRECTORY_NAME,
        ignore_errors=True,
    )


def stage_settings(
    expiry_window: float = 10_000.0,
    pinpoint_bundle_cap: int = 9,
    quote_per_hit: int = 4_000,
    quote_total: int = 40_000,
    card_total: int = 0,
    map_total: int = 0,
    tree_node_budget: int = 500,
    graph_node_budget: int = 500,
    todo_map_max_chars: int = 4_000,
    retrieve_candidate_floor: float = -1.0,
) -> SurfaceSettings:
    """넉넉한 자리표 한 벌 — 그 값이 과녁인 시험만 좁힌다.

    여기 적힌 숫자는 «시험이 고른 값»이지 설계값이 아니다(잔여 자리표).

    ★*card_total*·*map_total* 만 0에서 출발한다 — 그 층 이전의 응답 꼴이 여기서
    기본이라 카드·지도 산문을 무는 시험만 값을 세운다(두 층의 회귀 경계가 곧 이
    기본값이다).

    ★*retrieve_candidate_floor* 는 −1(문턱 없음)에서 출발한다 — 시험 임베더의 낱말 가방 코사인은 측정된 모델의 것이
    아니라 제품 기본 0.7을 넘지 못한다. 문턱을 무는 시험만 값을 세운다.
    """
    return SurfaceSettings(
        expiry_window=expiry_window,
        pinpoint_bundle_cap=pinpoint_bundle_cap,
        quote_per_hit=quote_per_hit,
        quote_total=quote_total,
        card_total=card_total,
        map_total=map_total,
        tree_node_budget=tree_node_budget,
        graph_node_budget=graph_node_budget,
        todo_map_max_chars=todo_map_max_chars,
        retrieve_candidate_floor=retrieve_candidate_floor,
    )


def nos(indexes: Sequence[str]) -> List[int]:
    """node index 열(«12o»·«7c») → 번호 열 — get_nodes의 이웃 칸을 번호로 견주는 자리."""
    return [int(str(index).rstrip("ovfclt")) for index in indexes]


class SurfaceStage:
    """실 조립 하나 + 시험이 재료를 세우는 잔손."""

    def __init__(
        self,
        database_path: str,
        settings: Optional[SurfaceSettings] = None,
        embedder: Optional[Any] = None,
        background_fill: bool = False,
        initial_definition: Optional[StageDefinition] = None,
        citation_cap: int = 3,
        embed_generation: Optional[str] = None,
        declared_roles: Optional[Sequence[str]] = None,
        global_asking_policy: Optional[Path] = None,
        confrontation_floor: Optional[float] = -1.0,
    ) -> None:
        """*embedder*·*background_fill* 은 **채움의 꼴을 무는 시험**의 주입점이다.

        기본은 지금까지와 같다(결정적 fake · 동기 채움) — 배경 꼴을 무는 시험만
        문을 열어 그 스레드를 손으로 민다.

        *initial_definition* 은 **제 정의로 서는 저장소**의 시험의 주입점이다. 안
        주면 제품의 정의이고, 이 무대의 어휘 상수들(``GENERATION`` 등)이 그
        사슬의 것이다 — 다른 표를 주는 시험은 제 어휘를 스스로 안다.

        *citation_cap* 은 인용 동반 상한을 무는 시험의 주입점이다 — 제품 조립의
        기본(1)에서 회수 경로를 재는 시험만 좁힌다.

        *declared_roles* 는 이 무대가 선언하는 역할의 이름이다. 안 주면 그 정의의 역할
        전부를 제품의 문(declare_roles)으로 선언하고, 빈 묶음이면 선언하지 않는다.

        *global_asking_policy* 는 설계자가 사람에게 올리는 법의 전역 파일 자리다. 안 주면 전역 층이 없다.
        """
        # 초안 대면 정책 — 시험 임베더의 낱말 가방 코사인은 측정된 모델의 것이 아니라 제품 문턱 0.7을 넘지
        # 못한다. 그래서 무대는 저장소 옆 정책 파일에 문턱 −1을 써 두고(상한은 제품 기본 10), 문턱을 무는 시험만 None을
        # 주어 파일을 쓰지 않거나 스스로 쓴다. 이미 있는 파일은 덮지 않는다.
        policy_file = Path(database_path).resolve().parent / CONFRONTATION_POLICY_FILE_NAME
        if confrontation_floor is not None and not str(database_path).startswith(":") and not policy_file.exists():
            policy_file.parent.mkdir(parents=True, exist_ok=True)
            policy_file.write_text(json.dumps({"similarity_floor": confrontation_floor}), encoding="utf-8")
        self._declared_roles = declared_roles
        self._clock = 1_000.0
        # 무대가 세운 본문의 장부 — CAS에 실을 «읽은 그대로»의 자리(body_of).
        self._bodies: Dict[int, str] = {}
        self._subject_noun: Optional[int] = None
        self.embedder = embedder if embedder is not None else FakeEmbedder()
        self.assembly = ServiceAssembly.open(
            database_path=database_path,
            cache_path=f"{database_path}.embed-cache",
            settings=settings or stage_settings(),
            embedder=self.embedder,
            initial_definition=initial_definition,
            clock=self.tick,
            citation_cap=citation_cap,
            background_fill=background_fill,
            # 색인 디렉터리 이름의 세대 — 다른 세대의 색인을 무는 시험의 주입점.
            embed_generation=embed_generation,
            global_asking_policy=global_asking_policy,
        )
        # The writer thread installs the schema on its own connection when it starts, and no connection waits for a lock:
        # one answered read says it is done, so a test's second connection never meets it half way.
        self.assembly.read_store_label()
        self.write = AnsweringWrite(self.assembly.write())
        self.read = self.assembly.read()
        self._generation: Optional[int] = None
        self._other_generation: Optional[int] = None
        self.declare()

    def declare(self, *role_names: str) -> None:
        """역할을 제품의 문으로 선언한다 — 이름을 안 주면 이 무대가 선언하기로 한 역할이다."""
        names: Sequence[str] = role_names
        if not names:
            names = self._declared_roles if self._declared_roles is not None else self.role_names()
        if not names:
            return
        answered = self.write.declare_roles({"role_names": list(names)})
        assert answered["ok"], answered

    def role_names(self) -> List[str]:
        """이 저장소의 정의가 쥔 역할의 이름 전부."""
        return list(self.assembly.process_definition().roles().names().values())

    @contextmanager
    def another_writer(self, caller_key: str = "stage:another-writer") -> Iterator["SurfaceStage"]:
        """이 안의 쓰기는 다른 호출자의 것이다 — 그 호출자는 제 역할을 선언한다.

        역할을 좁게 선언했거나 선언하지 않은 호출자를 재는 시험이, 그 호출자가 읽을 재료를 세우는 자리다.
        """
        from lncontextservice.surface.call_attribution import CallerResolution, attributed_as

        with attributed_as(CallerResolution(caller_key=caller_key)):
            self.declare(*self.role_names())
            yield self

    def as_session(
        self, namespace: str, session_id: str, context_id: str
    ) -> "SurfaceStage":
        """이 무대를 **호스트 세션에 결속된 연결 문맥 하나**로 세운다.

        조립은 그대로이고 쓰기·읽기 표면만 그 문맥의 장부 위에 선다
        — 직접 stdio 서버·Hermes direct 가 세우는 것과 같은 꼴이다.
        결속은 실 배선에서 훅이 세우지만 여기서는 무대가 대신 선다.
        """
        from lncontextservice.surface.session_state import SessionKey, SessionStateFile

        database_path = self.assembly.database_path()
        assert database_path is not None
        state = SessionStateFile.beside(database_path)
        assert state is not None
        outcome = state.bind(SessionKey(namespace, session_id), context_id)
        assert outcome.kind in {"bound", "idempotent"}, outcome
        surfaces = self.assembly.conversation(self.assembly.session_ledger(context_id))
        self.write = AnsweringWrite(surfaces.write)
        self.read = surfaces.read
        self.declare()
        return self

    def generation(self) -> int:
        """기본 세대 — 컨셉의 파생 부모(«세대» 신설).

        세대는 메이저 버전이자 최상위 구분자라 대부분의 시험에서 과녁이 아니다
        — 한 벌을 lazy하게 세워 두고, 부모 없이 놓인 비-세대 항목은 그 아래로
        붙인다. 세대 자체가 과녁인 시험만 ``plant(..., GENERATION)`` 을 쓴다.
        """
        if self._generation is None:
            self._generation = self._existing_generation()
        if self._generation is None:
            planted = self.plant("기본 세대", GENERATION)
            assert planted["ok"], planted
            self._generation = int(planted["result"]["node_no"])
        return self._generation

    def other_generation(self) -> int:
        """기본 세대 말고 초안을 여는 둘째 세대 — 한 벌을 lazy하게 세운다.

        계층 대면에서 같은 부모 아래 같은 stage의 node는 형제 칸으로 가고 유사도
        히트가 되지 않는다. 유사도 히트의 접힘·예산·카드를 무는 시험은 심은 node와 다른
        세대에서 초안을 열어, 심은 node가 형제가 아니라 히트로 서게 한다.
        """
        if self._other_generation is None:
            planted = self.plant("초안을 여는 세대", GENERATION, ROOT_NODE_NO)
            assert planted["ok"], planted
            self._other_generation = int(planted["result"]["node_no"])
        return self._other_generation

    def _existing_generation(self) -> Optional[int]:
        """이미 누운 세대를 재사용한다 — 같은 저장소를 다시 열어도 하나뿐.

        무대를 새로 열 때마다 세대를 또 심으면 «저장소를 다시 연 것»이 «항목이
        하나 늘어난 것»이 되어, 편입 수를 세는 시험이 무대의 부작용을 잰다.
        """
        answer = self.read.get_subtree({})
        if not answer.get("ok"):
            return None
        for row in answer["result"].get("rows", ()):
            if row.get("stage_tag") == GENERATION:
                return int(row["node_no"])
        return None

    def _under_generation(
        self, stage_tag: str, parent: Optional[int]
    ) -> int:
        """부모를 안 준 항목의 자리는 **표가 정한다** — 뿌리에 곧바로 설 수 있는
        태그(세대·창고 갈래의 첫 칸)면 프로젝트 루트 아래이고, 아니면 기본 세대
        아래다.

        태그 이름을 손으로 비교하면 표가 갈래질 때 무대만 옛 사슬 위에서 돈다.
        어휘 밖 태그는 여기서 판정하지 않는다 — 그 거절은 표면의 몫이다.
        """
        if parent is not None:
            return parent
        process = self.assembly.process_definition()
        if stage_tag in (process.name_of(tag) for tag in process.allowed_from(process.root_tag())):
            return ROOT_NODE_NO
        return self.generation()

    def close(self) -> None:
        self.assembly.stop()

    # ------------------------------------------------------------ 시계

    def tick(self) -> float:
        """부를 때마다 1초 — 판·사건의 시각이 안 겹치게."""
        self._clock += 1.0
        return self._clock

    def advance(self, seconds: float) -> None:
        """만료 창을 넘기는 등 크게 건너뛴다."""
        self._clock += seconds

    # -------------------------------------------------------- 재료 세우기

    def draft(
        self,
        summary: str,
        stage_tag: str,
        parent: Optional[int] = None,
        body: Optional[str] = None,
    ) -> Dict[str, Any]:
        if self._is_concept(stage_tag) and self._takes_structured_specs():
            # concept 의 초안은 그 전용 문으로만 열린다 — 요지는 동사와 그 한정어, 본문은 이유로 싣고, 주어는 이 무대의
            # 명사 하나다. 응답은 create_draft 와 같은 꼴이고 확정은 commit_draft 나 modify_and_commit_concept_draft 다.
            parts = concept_verb_parts(summary)
            return self.concept_draft([self.subject_noun()], parts.pop("verb_text"),
                                      body if body is not None else f"{summary}의 본문",
                                      parent=self._under_generation(stage_tag, parent), **parts)
        payload: Dict[str, Any] = {
            "summary_text": summary,
            "body_text": body if body is not None else f"{summary}의 본문",
            "stage_name": stage_tag,
            "author_text": "시험",
        }
        payload["parent_no"] = self._under_generation(stage_tag, parent)
        return self.write.create_draft(payload)

    def subject_noun(self) -> int:
        """이 무대가 concept 초안의 주어로 쓰는 명사 하나 — 처음 부를 때 뿌리 아래 세운다."""
        if self._subject_noun is None:
            self._subject_noun = self.noun("시험 주어")
        return self._subject_noun

    def plant(
        self,
        summary: str,
        stage_tag: str,
        parent: Optional[int] = None,
        body: Optional[str] = None,
        verdict: Optional[str] = None,
        responses: Optional[Mapping[int, str]] = None,
        cited: Optional[Sequence[int]] = None,
    ) -> Dict[str, Any]:
        """2스텝을 **표면으로** 지나 항목 하나 — 확정 응답을 그대로 돌려준다.

        *cited* 는 근거 인용(``cited_nos``)이다. 확정은 대면 관계 답을 받지 않으므로
        *responses* 는 이렇게 옮긴다: ``complements`` 는 ``sibling_complement_nos`` 로 확정이 싣고, ``unrelated``
        는 아무것도 눕히지 않으며, ``related`` 는 옛 저장소가 담은 related 연결 행을 확정 뒤에 그대로 재현한다
        (:meth:`stamp_related_link`). 그 밖의 낱말은 이 무대가 loud로 거절한다.

        판정을 실을 때는 그 전용 문(``modify_and_commit_draft_as_verdict``)이
        선다 — 판정 칸은 일반 확정 문의 스키마에 아예 없다.
        """
        text = body if body is not None else f"{summary}의 본문"
        resolved = self._under_generation(stage_tag, parent)
        if verdict is None and self._is_concept(stage_tag) and self._takes_structured_specs():
            return self._plant_legacy_concept(summary, text, stage_tag, resolved, responses, cited)
        opened = self.draft(summary, stage_tag, resolved, body=text)
        assert opened["ok"], opened
        self._bodies[opened["result"]["draft_no"]] = text
        payload: Dict[str, Any] = {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": summary,
            "body_text": text,
            "stage_name": stage_tag,
            "parent_no": resolved,
            "author_text": "시험",
        }
        answers = dict(responses or {})
        unknown = {word for word in answers.values()} - {"related", "complements", "unrelated"}
        if unknown:
            raise ValueError(f"plant takes no relation answer {sorted(unknown)} — the commit has no such argument")
        complements = [number for number, word in answers.items() if word == "complements"]
        if complements:
            payload["sibling_complement_nos"] = complements
        if cited:
            payload["cited_nos"] = list(cited)
        if verdict is None:
            committed = self.write.modify_and_commit_draft(payload)
        else:
            # verdict 문은 값 인자를 받지 않고 done 을 싣는다. 그 밖의 값은
            # 옛 저장의 판이라 정상 등록으로 설 수 없으므로, 세운 뒤 저장 칸만 고친다.
            committed = self.write.modify_and_commit_draft_as_verdict(payload)
            if verdict != VERDICT_DONE and committed.get("ok"):
                self.stamp_stored_verdict(committed["result"]["node_no"], verdict)
        if committed.get("ok"):
            for number, word in answers.items():
                if word == "related":
                    self.stamp_related_link(committed["result"]["node_no"], number)
        return committed

    def noun(
        self, term: str, number: str = "singular", definition: Optional[str] = None,
        parent: int = ROOT_NODE_NO, singular_no: Optional[int] = None,
    ) -> int:
        """명사 하나를 그 전용 문으로 세운다 — ``create_noun_draft`` 뒤 ``commit_draft``, 번호를 돌려준다."""
        payload: Dict[str, Any] = {"parent_no": parent, "term_text": term, "number_tag": number,
                                   "definition_text": definition or f"{term}의 정의", "author_text": "시험"}
        if singular_no is not None:
            payload["singular_noun_no"] = singular_no
        opened = self.write.create_noun_draft(payload)
        assert opened["ok"], opened
        committed = self.write.commit_draft({"draft_no": opened["result"]["draft_no"], "parent_no": parent})
        assert committed["ok"], committed
        node_no = int(committed["result"]["node_no"])
        # 대체의 CAS 가 읽는 본문 — 명세가 렌더한 그 글이다.
        read = self.read.get_nodes({"node_nos": [node_no]})
        self._bodies[node_no] = read["result"]["entries"][0]["item"]["body_text"]
        return node_no

    def concept_draft(self, subjects: Sequence[int], verb: str, reason: str, parent: Optional[int] = None,
                      **parts: Any) -> Dict[str, Any]:
        """``create_concept_draft`` 한 번 — 부모를 안 주면 기본 세대 아래다."""
        payload: Dict[str, Any] = {"parent_no": self.generation() if parent is None else parent,
                                   "subject_noun_nos": list(subjects), "verb_text": verb, "reason_text": reason,
                                   "source_text": "시험 결정", "author_text": "시험", **parts}
        opened: Dict[str, Any] = self.write.create_concept_draft(payload)
        return opened

    def _write_surface(self) -> WriteSurface:
        """감싼 쓰기 표면 안의 :class:`WriteSurface` — 무대의 잔손만 이것을 쓴다."""
        inner: Any = self.write
        while not isinstance(inner, WriteSurface):
            inner = inner._inner
        return inner

    def _is_concept(self, stage_name: str) -> bool:
        """그 이름이 이 저장소의 concept stage 인가 — 이름은 저장소마다 바뀔 수 있어 식별자로 본다."""
        names = self.assembly.process_definition().names()
        return any(one == ids.CONCEPT_ID and name == stage_name for one, name in names.items())

    def _takes_structured_specs(self) -> bool:
        takes, _ = self._write_surface()._probe(StructuredStoreProbe())
        return bool(takes)

    def _plant_legacy_concept(
        self, summary: str, body: str, stage_name: str, parent: int, responses: Optional[Mapping[int, str]],
        cited: Optional[Sequence[int]],
    ) -> Dict[str, Any]:
        """옛 0.4의 자유 산문 concept 하나를 재현한다(결정 — 설계의 우회 차단 아래 안 A).

        명사 stage 를 가진 저장소에서 concept 은 ``create_concept_draft`` 로만 열린다. 그 전에 자유 산문으로 쓰인
        concept 을 담은 저장소의 검색·대면·대체·이행을 재는 시험이 많아서, 이 무대는 ``stamp_related_link``·
        ``stamp_stored_verdict`` 처럼 표면으로 설 수 없는 그 node 를 본체의 등록 길(``ReserveOp`` + ``RegisterOp``)로
        눕힌다. 요지·본문·부모·인용·보완·번호 발급은 표면의 두 스텝과 같고, 역할·물러난 stage·대면 정책 판정도 표면이
        하는 그대로 거친다. 표면의 우회 차단은 건드리지 않는다 — 그 거절은 따로 시험한다.
        """
        surface = self._write_surface()
        stage_id = {name: one for one, name in self.assembly.process_definition().names().items()}[stage_name]
        answers = dict(responses or {})
        unknown = {word for word in answers.values()} - {"related", "complements", "unrelated"}
        if unknown:
            raise ValueError(f"plant takes no relation answer {sorted(unknown)} — the commit has no such argument")
        try:
            notices = surface._role_notices(TOOL_CREATE_DRAFT, stage_id, parent, has_verdict=False, reproduces=True)
            surface._require_confrontation_policy(TOOL_CREATE_DRAFT)
            opened = surface._submission.run(TOOL_CREATE_DRAFT, ReserveOp(
                gist=summary, body=body, stage_tag=stage_id, parent_no=parent,
                confrontation=surface._confrontation_of_caller(), now=self.tick(),
                expiry_window=surface._settings.expiry_window(), actor="시험"))
            roles = surface._held_roles()
            outcome = surface._submission.run(TOOL_MODIFY_AND_COMMIT_DRAFT, RegisterOp(
                request=RegisterRequest(
                    reservation_no=opened.reservation_no, derivation_ref=parent, gist=summary, body=body,
                    stage_tag=stage_id, citations=tuple(cited or ()),
                    complements=tuple(no for no, word in answers.items() if word == "complements"),
                    todo_stage_tags=roles.todo if roles.is_declared() else None, actor="시험"),
                corpus=surface._corpus, confrontation=surface._confrontation_of_caller(), now=self.tick(),
                surface=TOOL_MODIFY_AND_COMMIT_DRAFT, caller_key=revision_caller_key(), session_of=main_session_of))
        except SurfaceRejection as rejection:
            return self._named(refused(TOOL_MODIFY_AND_COMMIT_DRAFT, surface_rejection_dict(rejection), ()))
        except WriteRejection as rejection:
            return self._named(refused(TOOL_MODIFY_AND_COMMIT_DRAFT, write_rejection_dict(rejection), ()))
        surface._note_written(outcome.item_no)
        surface._note_own_commit(opened.reservation_no, outcome.item_no, outcome.revision_ordinal, False)
        self._bodies[opened.reservation_no] = body
        for number, word in answers.items():
            if word == "related":
                self.stamp_related_link(outcome.item_no, number)
        return self._named(answered(TOOL_MODIFY_AND_COMMIT_DRAFT, register_dict(outcome, surface._levels), notices))

    def _named(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """표면의 출구가 하는 그대로 — 봉투의 stage 식별자를 지금 이름으로 적는다."""
        doors: Any = self.write
        while not isinstance(doors, StageNameDoors):
            doors = doors._inner
        named: Dict[str, Any] = with_notices(doors._names().named(envelope), doors._announced())
        return named

    def stamp_related_link(self, from_no: int, to_no: int) -> None:
        """옛 저장소의 related 연결 행 하나를 재현한다(설계가 눕혔던 꼴, 설계 이전).

        확정 문이 관계 답을 받지 않게 된 뒤로 이 행은 표면으로 설 수 없다. 그 행을 담은 옛 저장소가
        get_links_around_nodes·백업 왕복에서 그대로 읽히는지를 무는 시험만 이 잔손을 쓴다. 칸은 본체가
        눕혔던 것과 같다: 대상의 그때 판(target_ordinal)과 시각.
        """
        database_path = self.assembly.database_path()
        assert database_path is not None
        connection = sqlite3.connect(database_path)
        try:
            with connection:
                (ordinal,) = connection.execute(
                    "SELECT MAX(ordinal) FROM item_revision WHERE item_no = ?", (to_no,)
                ).fetchone()
                assert ordinal is not None, f"no revision of {to_no} to link to"
                connection.execute(
                    "INSERT INTO related_link (from_no, to_no, target_ordinal, at) VALUES (?, ?, ?, ?)",
                    (from_no, to_no, ordinal, time.time()),
                )
        finally:
            connection.close()

    def stamp_stored_verdict(self, item_no: int, verdict: str) -> None:
        """옛 저장소의 처분 판을 재현한다 — add 판의 처분 칸을 직접 고쳐 쓴다.

        쓰기 어휘가 done 하나라 changed 판은 표면으로 설 수 없다.
        그 판을 담은 옛 저장소가 그대로 읽히는지를 무는 시험만 이 잔손을 쓴다
        (칸 제약은 저장 어휘를 그대로 보므로 밖의 값은 여기서 loud로 죽는다).
        """
        database_path = self.assembly.database_path()
        assert database_path is not None
        connection = sqlite3.connect(database_path)
        try:
            connection.execute(
                "UPDATE item_revision SET disposition = ? "
                "WHERE item_no = ? AND verb = 'add'",
                (verdict, item_no),
            )
            connection.commit()
        finally:
            connection.close()

    def new_reading_context(self) -> None:
        """심기를 끝내고 읽는 컨텍스트를 새로 연다 — 무대가 심은 node 는 다른 컨텍스트가 쓴 것이 된다.

        뒤로는 이 무대가 심은 node 도 이 무대의 수명 장부에 적힌다(쓴 컨텍스트에게는 이미 건넨
        것이다). «누군가 써 둔 저장소를 처음 읽는 행위자»를 재는 시험은 심은 뒤 이것을 불러 장부를 비운다
        — 새 context epoch 와 같은 비우기이고, 고지 없이 비운다(그 고지를 재는 시험이 아니다).
        """
        self.write._inner._delivered.forget_all("the stage opens a new reading context")

    def number_of(
        self,
        summary: str,
        stage_tag: str,
        parent: Optional[int] = None,
        **kwargs: Any,
    ) -> int:
        """세우고 번호만 — 응답을 안 볼 자리의 잔손."""
        registered = self.plant(summary, stage_tag, parent, **kwargs)
        assert registered["ok"], registered
        item_no = registered["result"]["node_no"]
        assert isinstance(item_no, int)
        return item_no

    def ladder(
        self,
        parent: int,
        tags: Sequence[str] = (
            BEHAVIOUR,
            IMPLEMENTATION,
            INTEGRATION,
        ),
        prefix: str = "칸",
    ) -> Tuple[int, ...]:
        """사다리를 한 칸씩 채운다(사다리 강제) — 매듭이 설 자리까지."""
        planted: List[int] = []
        current = parent
        for tag in tags:
            current = self.number_of(f"{prefix} {tag}", tag, current)
            planted.append(current)
        return tuple(planted)

    def body_of(self, item_no: int) -> str:
        """그 항목의 현행 본문 — 두 CAS에 실을 «읽은 그대로»의 자리.

        핀포인트로 되묻지 않는 이유는 그 창구가 **이번 수명에 이미 제시한 본문을
        접기** 때문이다 — 접힌 답을 CAS에 실으면 시험이 재료를 못 세운
        자리를 «지어낸 본문»으로 만나게 된다. 무대가 세운 본문은 무대가 안다.
        """
        return self._bodies[item_no]

    def supersede(
        self, node_no: int, leaf_no: int, reason_no: int
    ) -> Dict[str, Any]:
        """대체 한 번을 **표면으로** 지난다."""
        return self.write.supersede_node_by_newer_leaf(
            {
                "node_no": node_no,
                "leaf_no": leaf_no,
                "target_expected_body_text": self.body_of(node_no),
                "successor_expected_body_text": self.body_of(leaf_no),
                "reason_no": reason_no,
                "author_text": "시험",
            }
        )

    def verdict_under(
        self,
        target: int,
        tags: Sequence[str] = (
            BEHAVIOUR,
            IMPLEMENTATION,
            INTEGRATION,
        ),
        verdict: str = VERDICT_DONE,
        prefix: str = "매듭길",
    ) -> int:
        """*target* 아래로 사다리를 놓고 종단에 판정을 실은 잎 하나."""
        rungs = self.ladder(target, tags, prefix=prefix)
        return self.number_of(
            f"{prefix} 매듭",
            REFLECTION,
            rungs[-1],
            verdict=verdict,
        )
