"""surface_settings — 표면 층이 쥐는 수치 한 자리.

수치는 **한곳에 모아 상수로 관리한다.** 프로브 몇 번으로 나온 값에 절대적
지위를 주지 않는다는 것이 이 체계의 기준이고(환경과 조건이 바뀌면 값도
바뀐다), 그래서 값에는 SSOT 항목을 주지 않는다. 그러나 그것이 값을 흩어 두라는
뜻은 아니다 — 오히려 모아 두어야 다음 측정이 어디를 고칠지 알고, 놓치지 않는다.

값은 근거의 굳기로 갈리되 **같은 자리에 산다.** 섞어 두면 측정된 값과 아직
안 된 값이 한 얼굴이 되므로 표식으로 가른다.

1. **측정 확정분** — 프로브가 값을 낸 자리. 값 옆에 근거를 적는다.
2. **미측정분** — 아직 재지 않은 자리. 값 옆에 «미측정»과 지금 값이 어디서
   왔는지를 적는다. 값이 없는 것이 아니라 **근거가 아직 얇은** 것이므로,
   상수를 안 두고 밖에서 받는 것은 답이 아니다. 밖에서 받으면 그 값이 오히려
   추적 불가능한 자리(배선 파일)로 흩어진다.

★**시스템 구성 상수를 환경변수로 빼지 않는다.** 아래 값들은 사용자가 제 사정에
맞춰 정하는 값이 아니라 이 시스템이 어떻게 구성되는가의 값이다. 사용자·기계가
정하는 것(임베딩 서버 주소 하나)만 프로세스 경계로 나간다 — 로그 수준은 명령줄
인자이고, 저장소의 자리는 발견이 계산한다.

★**재수출하지 않는다**: 같은 수치가 두 이름을 가지면 소유자가 둘이 된다. 다른
모듈이 이미 소유한 값은 여기 베끼지 않고 **그 자리에서 import** 한다.

| 자리 | 값 | 소유자 |
|---|---|---|
| 등록 표류 문턱 | 0.21 | :mod:`~lncontext.body.write_thresholds` ``REGISTRATION_DRIFT_THRESHOLD`` |
| 요지 상한 | 120자 | 〃 ``GIST_MAX_CHARS`` |
| 본문 상한(미설정 기본) | 900자 | 〃 ``BODY_MAX_CHARS_DEFAULT`` — 저장소의 값은 조립이 body_limit.json에서 읽어 ``body_max_chars`` 로 넣는다 |
| 이행 자식 수 고지 문턱 | 10 | 〃 ``MIGRATION_NOTICE_THRESHOLD`` |
| 표류 계량 청킹 | 창 900·겹침 180 | :mod:`~lncontext.body.confrontation` ``DRIFT_WINDOW``·``DRIFT_OVERLAP`` |
| 초안 대면 유사도 칸 문턱·상한 | 0.7·10 | :mod:`~lncontextservice.confrontation_policy` (정책 파일로 바꾼다) |
| 색인 버킷·문턱·재학습·재구축 | 720·2만·0.3·0.3 | **여기** |
| 색인 후보 예산 비율·하한·상한 | 0.2·4천 행·2만 행 | 〃 |
| retrieve 출력·리랭크 후보(고정)·후보 코사인 문턱 기본 | 15·50·0.7 | 〃 |
| 질의 상한 | 요지 상한 + 1 + 본문 상한 | 〃 (두 상한에서 계산) |
| node당 인용 상한 | 본문 상한 | 〃 (본문 상한을 따른다) |
| 표면 예산 아홉 | 아래 «미측정분» | 〃 |

소유자 칸이 다른 모듈을 이름한 줄은 그 모듈이 소유하고, «여기»부터 아래 줄은 이 모듈이 소유한다.
"""

from __future__ import annotations

import logging
from typing import Optional

from lncontext.body.reservation_ledger import DRAFT_OPEN_SECONDS
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT, GIST_MAX_CHARS
from lnsealedrecord.routing_policy import RoutingPolicy
from lncontext.verbatim.quotation_budget import QuotationBudget

logger = logging.getLogger(__name__)

# retrieve의 수 — 본문 출력 15·리랭크 후보 50은 고정이고 호출이 바꾸지 않는다(15는).
# 후보 코사인 문턱의 기본 0.7은 설계고, 그것만 호출 인자로 바꾼다.
RETRIEVE_OUTPUT_COUNT = 15
RETRIEVE_CANDIDATE_COUNT = 50
RETRIEVE_CANDIDATE_FLOOR_DEFAULT = 0.7

# ── 색인 라우팅 — 값의 근거는 방식 비교와 실 동일도메인 코퍼스의 측정이다. 일곱이 함께 색인의 모양을 정하므로 값 객체 하나로 흐른다.

# 버킷 목표 크기 — 중심 수는 살아 있는 행 수 ÷ 이 수와 √(행 수) 중 큰 쪽이다.
# 대결 프로브의 격자에서 720이 회수율·후보 수의 무릎이었고, 이 규칙에서 그 수가
# 이기는 자리는 제곱근이 지는 규모(버킷 목표의 제곱을 넘는 행 수)다.
INDEX_BUCKET_TARGET = 720
# 라우팅이 서는 문턱 행 수 — 이 아래는 전수가 정확하고 빠르다(2만 행 × 768차원의
# 곱은 한 자릿수 ms). 라우팅은 규모가 요구할 때만 선다.
INDEX_ROUTING_THRESHOLD = 20_000
# 판을 세운 뒤 늘어난 행이 그때 행 수의 이 비율을 넘으면 다시 세운다. 0.3이면
# 재학습 횟수가 로그 규모로 억제되고(1.3배마다 한 번) 중심의 낡음도 그만큼이다.
INDEX_RETRAIN_RATIO = 0.3
# 죽은 행과 고아의 합이 전체의 이 비율을 넘으면 재구축한다. 재학습과 같은 값을
# 쓰는 것은 우연이 아니라 «3할이면 무게가 눈에 띈다»는 같은 눈금이다 — 근거가
# 갈리는 날 두 상수도 갈린다.
INDEX_REBUILD_RATIO = INDEX_RETRAIN_RATIO

# 후보 예산 — 질의는 가까운 버킷을 «살아 있는 행 수 × 이 비율»이 찰 때까지 연다.
# 실 동일도메인 코퍼스 다섯(2만 문서·강한 이방성)에서 recall@10
# 0.95는 어떤 중심 수 규칙으로도 코퍼스의 5분의 1은 봐야 얻어졌고, 같은 후보 예산
# 이면 더 잘게 나눈 쪽이 언제나 이겼다 — 그래서 손잡이는 «몇 개를 여느냐»가 아니라
# «얼마를 보느냐»이고, 분할은 중심 수 규칙이 맡는다.
INDEX_CANDIDATE_SHARE = 0.2
# 예산의 하한 행 수 — 이 아래의 저장소에서는 예산이 살아 있는 행을 덮어 라우팅이
# 전수와 같아진다. 작은 저장소에서 비율만 쓰면 후보가 top-k에 견줘 너무 얇아져
# 회수율이 먼저 무너지고, 그만한 저장소는 전수로 재도 한 자릿수 ms다.
INDEX_CANDIDATE_FLOOR = 4_000
# 예산의 상한 행 수 — 큰 저장소에서 질의 시간을 묶는 자리다. 비율만 두면 후보 수가
# 저장소와 함께 자라 질의가 규모의 함수가 된다. ★100만 규모 실 분포의 회수율은
# **미측정**이다(설계의 남는 경계) — 이 상한은 지연을 묶은 값이지 그 규모의
# 회수율을 보증한 값이 아니다.
INDEX_CANDIDATE_CEILING = 20_000

# ── 표면 예산 아홉 — **미측정분**. 값이 없는 것이 아니라 근거가 아직 얇다.
# 지금 값은 운용에서 굴러온 잠정이고, 재측정의 사정거리를 잃지 않도록 각 줄이
# 제 출처를 밝힌다. 이 아홉은 시스템 구성값이지 사용자가 정하는 값이 아니므로
# 프로세스 경계로 내보내지 않는다(모듈 도크).

# 예약이 열려 있을 수 있는 초의 기본값 — 수와 근거는 초안 장부가 쥔다.
EXPIRY_WINDOW_SECONDS = DRAFT_OPEN_SECONDS
# 한 번의 번호 조회가 나를 수 있는 고유 번호 수. 산식은 서 있다 —
# ⌊응답 예산_tok ÷ 889⌋ (한 벌 p90 = 1,565자의 보수 토큰 환산). 이 값은 예산
# 8k를 가정한 것이고, **응답 예산 정책이 서면 산식이 값을 다시 낸다**.
PINPOINT_BUNDLE_CAP = 9
# 검색 히트 하나가 쓸 수 있는 인용 글자는 상수가 아니다 — 본문 상한을 한글 글자 수 1:1로 따른다.
# 아래 총합과 함께 인용 예산의 **제품 유효값**이고, 값객체
# :class:`QuotationBudget` 의 단독 기본값(420·2,000)은 조립 밖에서 값객체를 직접 세우는 자리의 눈금이다.
# 한 응답이 인용에 쓸 수 있는 글자 총량. 대면 예산의 실측 착지값이다
# (2026-08-14) — 아홉 중 근거가 가장 두꺼운 자리다.
QUOTE_TOTAL_CHARS = 10_000
# 응답 하나의 조망 카드 글자 총량. **미측정** — 운용 잠정. 0이면 카드 층이
# 서지 않는다(그 층 이전의 응답 꼴).
CARD_TOTAL_CHARS = 2_000
# 응답 하나의 지도 산문 글자 총량. **미측정** — 운용 잠정. 0이면 산문 층이
# 서지 않고 수요 신호도 남지 않는다.
MAP_TOTAL_CHARS = 2_000
# 계층 조회가 훑을 노드의 천장. **미측정** — 파생 상태 표가 선 뒤로 이 값은
# 정상 경로를 자르지 않고 폭주 방지 밸브로만 남는다.
TREE_NODE_BUDGET = 100_000
# 연결관계도가 펼칠 노드의 천장. **미측정** — 한 번에 읽히는 그림의 크기로
# 잡은 잠정이다.
GRAPH_NODE_BUDGET = 500
# 남은 일의 지도가 쓸 글자 예산. **미측정** — 세션 시작 주입에 실리는 크기로
# 잡은 잠정이다.
TODO_MAP_MAX_CHARS = 4_000
RECENT_ACCESS_MAX_CHARS = 4_000
# 세션 공급 글 전체의 상한. Claude Code 가 훅 출력을 1만 자에서 파일로 빼고
# 앞머리만 문맥에 남기므로 그보다 아래에 둔다. 넘치면 최근 파일 접근 절부터 줄인다.
SESSION_SUPPLY_MAX_CHARS = 9_500
# 계층 조회 한 페이지의 직렬화 글자 예산. **미측정** — 지원
# 호스트가 한 도구 결과를 자르지 않는 크기 쪽으로 잡은 잠정이다. 부르는 쪽의
# ``char_max`` 가 안 오면 이 값이 서고, 오면 이 값이 천장이다.
TREE_MAX_CHARS = 60_000
# 계층 조회 ``char_max`` 의 하한 — 한 행(요지 상한 포함)과 봉투가 늘 들어가는
# 크기라, 한 행이 예산을 넘는 특례를 두지 않는다.
TREE_MIN_CHARS = 1_000


class SurfaceSettings:
    """표면 층의 예산 아홉 — 모듈 상수를 기본으로 쥐고 loud로 검증한다.

    - *expiry_window* — 예약이 열려 있을 수 있는 초.
    - *pinpoint_bundle_cap* — 번호 조회의 묶음 상한.
    - *body_max_chars* — 이 저장소의 본문 상한. 질의 상한과 node당 인용 상한이 이 값에서 나온다.
    - *quote_per_hit* · *quote_total* — 검색·번호 조회의 인용 예산. *quote_per_hit* 를 주지 않으면(제품의 조립은
      주지 않는다) *body_max_chars* 를 따른다; 주는 것은 예산 갈래를 재는 시험 무대다.
    - *card_total* — 응답 하나의 **조망 카드** 글자 총량.
    - *map_total* — 응답 하나의 **지도 산문** 글자 총량.
    - *tree_node_budget* · *graph_node_budget* · *todo_map_max_chars* —
      계층·연결관계도·남은 일 지도의 예산 상한.
    - *tree_max_chars* — 계층 조회 한 페이지의 글자 예산(하한
      ``TREE_MIN_CHARS``).

    값을 안 주면 모듈 상수를 쓴다. 그 상수는 근거와 «미측정» 표식을 달고 이
    파일에 서 있으므로 조용한 기본값이 아니다 — 어디서 온 숫자인지 값 옆이
    답한다. 주면 그 값이 상수를 덮고, 어느 쪽이든 loud 검증을 지난다.

    ★**예산은 정책이지 부르는 쪽의 값이 아니다**: 여기 선 값이 **정책의 천장**
    이고, 부르는 쪽은 그보다 **좁게만** 물을 수 있다(넓히려는 요청은 조용히
    깎지 않고 loud 거절 — 클램프 금지).
    """

    def __init__(
        self,
        *,
        expiry_window: float = EXPIRY_WINDOW_SECONDS,
        pinpoint_bundle_cap: int = PINPOINT_BUNDLE_CAP,
        body_max_chars: int = BODY_MAX_CHARS_DEFAULT,
        quote_per_hit: Optional[int] = None,
        quote_total: int = QUOTE_TOTAL_CHARS,
        card_total: int = CARD_TOTAL_CHARS,
        map_total: int = MAP_TOTAL_CHARS,
        tree_node_budget: int = TREE_NODE_BUDGET,
        graph_node_budget: int = GRAPH_NODE_BUDGET,
        todo_map_max_chars: int = TODO_MAP_MAX_CHARS,
        tree_max_chars: int = TREE_MAX_CHARS,
        retrieve_candidate_floor: float = RETRIEVE_CANDIDATE_FLOOR_DEFAULT,
    ) -> None:
        self._require_positive("expiry_window", expiry_window)
        self._require_positive("pinpoint_bundle_cap", pinpoint_bundle_cap)
        self._require_positive("body_max_chars", body_max_chars)
        if quote_per_hit is not None:
            self._require_positive("quote_per_hit", quote_per_hit)
        self._require_positive("quote_total", quote_total)
        self._require_non_negative("card_total", card_total)
        self._require_non_negative("map_total", map_total)
        self._require_positive("tree_node_budget", tree_node_budget)
        self._require_positive("graph_node_budget", graph_node_budget)
        self._require_positive("todo_map_max_chars", todo_map_max_chars)
        if tree_max_chars < TREE_MIN_CHARS:
            raise ValueError(
                f"surface budget tree_max_chars must be at least "
                f"{TREE_MIN_CHARS}: got {tree_max_chars!r}. Below that one "
                "row with its envelope may not fit in a page."
            )
        self._expiry_window = float(expiry_window)
        self._pinpoint_bundle_cap = int(pinpoint_bundle_cap)
        self._body_max_chars = int(body_max_chars)
        # 주지 않은 node당 인용 상한은 본문 상한이다 — 갈아 끼울 때(:meth:`with_body_max_chars`) 따라간다.
        self._quote_per_hit_given: Optional[int] = None if quote_per_hit is None else int(quote_per_hit)
        self._quote_per_hit = self._body_max_chars if quote_per_hit is None else int(quote_per_hit)
        self._quote_total = int(quote_total)
        self._card_total = int(card_total)
        self._map_total = int(map_total)
        self._tree_node_budget = int(tree_node_budget)
        self._graph_node_budget = int(graph_node_budget)
        self._todo_map_max_chars = int(todo_map_max_chars)
        self._tree_max_chars = int(tree_max_chars)
        # retrieve 후보 코사인 문턱의 기본 — 부르는 쪽이 candidate_cosine_floor로 바꿀 수 있다.
        if not -1.0 <= retrieve_candidate_floor <= 1.0:
            raise ValueError(
                f"surface budget retrieve_candidate_floor must be between -1 and 1: got {retrieve_candidate_floor!r}"
            )
        self._retrieve_candidate_floor = float(retrieve_candidate_floor)
        logger.info(
            "surface budgets — expiry window %.1fs · pinpoint bundle %d · body limit %d · "
            "quote budget %d/%d · overview cards %d chars · map prose %d "
            "chars · tree %d · graph %d · todo %d chars · tree page %d "
            "chars",
            self._expiry_window,
            self._pinpoint_bundle_cap,
            self._body_max_chars,
            self._quote_per_hit,
            self._quote_total,
            self._card_total,
            self._map_total,
            self._tree_node_budget,
            self._graph_node_budget,
            self._todo_map_max_chars,
            self._tree_max_chars,
        )

    def expiry_window(self) -> float:
        """예약이 열려 있을 수 있는 초 — 넘으면 만료 스윕이 눕힌다."""
        return self._expiry_window

    def pinpoint_bundle_cap(self) -> int:
        """핀포인트 묶음의 고유 번호 상한 — 초과는 자르지 않고 거절."""
        return self._pinpoint_bundle_cap

    def body_limit_known(self) -> bool:
        """이 설정이 한 저장소의 본문 상한을 아는가 — 저장소를 연 조립이 지은 설정은 안다."""
        return True

    def body_max_chars(self) -> int:
        """이 저장소의 본문 상한 — 세 쓰기 문의 형식, 설명, 색인의 한 덩어리 판정이 같은 값을 쓴다."""
        return self._body_max_chars

    def query_chars_cap(self) -> int:
        """질의 상한 — 요지 상한 + 줄바꿈 + 본문 상한.

        형식을 지난 초안의 대면 질의는 이 상한에 닿지 않아 잘리지 않고, retrieve_nodes 자유 질의만 넘을 때 앞부분이
        남는다. 자르는 것은 답이 아니라 질의다.
        """
        return GIST_MAX_CHARS + 1 + self._body_max_chars

    def with_body_max_chars(self, body_max_chars: int) -> "SurfaceSettings":
        """본문 상한만 *body_max_chars* 로 갈아 끼운 한 벌 — 저장소를 연 조립이 body_limit.json의 값을 넣는다.

        주지 않았던 node당 인용 상한은 새 본문 상한을 따르고, 시험이 준 값은 그대로다.
        """
        return SurfaceSettings(
            expiry_window=self._expiry_window,
            pinpoint_bundle_cap=self._pinpoint_bundle_cap,
            body_max_chars=body_max_chars,
            quote_per_hit=self._quote_per_hit_given,
            quote_total=self._quote_total,
            card_total=self._card_total,
            map_total=self._map_total,
            tree_node_budget=self._tree_node_budget,
            graph_node_budget=self._graph_node_budget,
            todo_map_max_chars=self._todo_map_max_chars,
            tree_max_chars=self._tree_max_chars,
            retrieve_candidate_floor=self._retrieve_candidate_floor,
        )

    def quote_per_hit(self) -> int:
        """인용 예산의 히트당 상한 — 제품 유효값이고 도구 설명이 이 값을 싣는다."""
        return self._quote_per_hit

    def quote_total(self) -> int:
        """인용 예산의 응답당 총량 — 제품 유효값이고 도구 설명이 이 값을 싣는다."""
        return self._quote_total

    def budget(self) -> QuotationBudget:
        """응답 **하나가** 나눠 쓸 인용 예산 — 부를 때마다 새 잔액.

        예산은 한 답의 자원이라 공유하면 두 번째 답이 첫 답의 잔액을 물려받는다
        (조용히 적게 인용하는 길).
        """
        return QuotationBudget(
            per_quote=self._quote_per_hit, total=self._quote_total
        )

    def retrieve_candidate_floor(self) -> float:
        """retrieve가 candidate_cosine_floor를 받지 않았을 때의 후보 코사인 문턱."""
        return self._retrieve_candidate_floor

    def card_total(self) -> int:
        """응답 하나의 **조망 카드** 글자 총량 — 전문 예산과 독립이다.

        전문 예산(:meth:`budget`)과 한 지갑을 쓰면 카드 층의 크기가 앞선 전문
        층의 씀씀이에 따라 흔들려, 같은 꼬리가 답마다 다른 해상도로 나온다.
        갈라 두면 «상위 몇 건은 전문·나머지는 조망»이 자리표 둘의 곱으로 선다.

        ★**0이 유효한 값이다**: 카드 층 부재 = 카드 이전의 응답 꼴. 다른 자리표와
        달리 0을 막지 않는 이유는 «무제한»으로 읽힐 여지가 없기 때문이다 — 여기서
        0은 «해상도 하나를 안 쓴다»는 명시적 선택이다.
        """
        return self._card_total

    def map_total(self) -> int:
        """응답 하나의 **지도 산문** 글자 총량 — 다른 두 예산과 독립이다.

        전문·카드와 지갑을 가르는 이유는 카드와 같다: 한 지갑이면 산문 층의 크기가
        앞 층의 씀씀이를 따라 흔들려 같은 꼬리가 답마다 다른 해상도로 나온다.

        ★**0이 유효한 값이다**: 산문 층 부재 = 산문 이전의 응답 꼴이고, 그때는
        수요 신호도 남지 않는다(안 쓰기로 한 해상도의 수요를 압축기에 흘리면 낳는
        일이 소비 없이 돈다).
        """
        return self._map_total

    def tree_node_budget(self) -> int:
        """계층구조가 훑을 노드의 천장 — 넘으면 «미상»으로 드러난다."""
        return self._tree_node_budget

    def graph_node_budget(self) -> int:
        """연결관계도가 펼칠 노드의 천장 — 초과는 «예산 초과»로 말한다."""
        return self._graph_node_budget

    def todo_map_max_chars(self) -> int:
        """TODO 지도가 쓸 글자 예산 — 절마다 fitting."""
        return self._todo_map_max_chars

    def tree_max_chars(self) -> int:
        """계층 조회 한 페이지의 글자 예산 천장이자 기본값."""
        return self._tree_max_chars

    def routing(self) -> RoutingPolicy:
        """색인 라우팅의 일곱 수 — 판의 모양과 후보 예산.

        버킷 목표·문턱·재학습·재구축이 판의 모양을 정하고, 예산의 비율·하한·상한이
        질의가 여는 폭을 정한다. 폭과 같은 결이다: 값의 SSOT는 이 모듈의 상수이고,
        쓰는 층은 값 객체 하나를 받아 «어떻게 쓰이는가»만 안다.
        """
        return RoutingPolicy(
            bucket_target=INDEX_BUCKET_TARGET,
            routing_threshold=INDEX_ROUTING_THRESHOLD,
            retrain_ratio=INDEX_RETRAIN_RATIO,
            rebuild_ratio=INDEX_REBUILD_RATIO,
            budget_share=INDEX_CANDIDATE_SHARE,
            budget_floor=INDEX_CANDIDATE_FLOOR,
            budget_ceiling=INDEX_CANDIDATE_CEILING,
        )

    @staticmethod
    def _require_positive(name: str, value: float) -> None:
        """0 이하는 조용히 «없음»으로 접지 않고 그 자리에서 올린다."""
        if value <= 0:
            raise ValueError(
                f"surface budget {name} must be positive: got {value!r}. "
                "Zero and negative values are not read as unlimited."
            )

    @staticmethod
    def _require_non_negative(name: str, value: int) -> None:
        """0은 **층 부재**라는 뜻이 있는 값이고, 음수는 여전히 뜻이 없다."""
        if value < 0:
            raise ValueError(
                f"surface budget {name} must be zero or greater: got "
                f"{value!r}. Zero means the layer is unused; a negative "
                "value has no meaning."
            )
