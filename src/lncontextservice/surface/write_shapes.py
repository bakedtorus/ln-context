"""write_shapes — 쓰기 문들이 **선언대로 받는 것**(계약).

각 문의 이름과 그 문이 받는 인자 한 벌이 여기 한 자리에 산다 — 표면
(:mod:`~lncontextservice.surface.write_surface`)이 이 선언을 읽어 형식층 검증을 세우고,
도구 카탈로그(:mod:`~lncontextservice.surface.tool_catalog`)가 같은 선언을 읽어 문을
광고한다.

★**삭제와 정정의 문이 걷혔다**: 삭제는 요건이 공집합이라 열린 적이
없었고(광고된 채 언제나 거절하는 문은 «왜 없나»를 말하는 것이 아니라 거짓말을
하는 것이다), 정정은 대체가 같은 일을 더 정직하게 한다.

★**뿌리 선언이 걷혔다**: ``parent_no`` 가 모든 문에서 필수이고,
최상위에 세울 때 적는 값이 프로젝트 루트 번호(:data:`~lncontext.interface_text.
ROOT_NODE_NO`)다 — «안 주면 뿌리»라는 추론이 사라져 «침묵 뿌리화»라는 물음
자체가 없다.

★**공백·정적 어휘도 선언이 진다**: ``non_blank`` 와 ``vocabulary``
가 선언에 서면 그 조건이 스키마로 광고되고 형식층이 거절한다 — 표면의 산문으로
흩어져 있던 «비었는가» 판정이 한 자리로 모인다.

★**초안 확정이 넷이고 이동이 둘이다**. 호출 모드를
플래그로 고르지 않으므로, «그대로 ⊥ 고쳐서»와 «일반 ⊥ 판정»의 네 조합이 각자
고정 인자 집합을 가진 제 문으로 선다. 이동도 마찬가지로 «부모만 ⊥ 층까지»가 두
문이고, 층을 바꾸는 문에서만 ``new_stage_tag`` 가 필수로 선언된다 — 한 인자의
유무로 다른 인자의 필수·금지가 뒤집히지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, Optional, Sequence, Tuple

from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT, GIST_MAX_CHARS
from lncontext.interface_text import (
    CANCEL_ALREADY_COVERED,
    COVERAGE_SCOPE_TOKENS,
    DECISION_FIT_TOKENS,
    DECISION_RELEVANCE_TOKENS,
    ROOT_NODE_NO,
    TOOL_COMMIT_DRAFT,
    TOOL_COMMIT_DRAFT_AS_VERDICT,
    TOOL_CREATE_DRAFT,
    TOOL_DISCARD_DRAFT,
    TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP,
    TOOL_MODIFY_AND_COMMIT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT,
    TOOL_MOVE_CONCEPT_SUBTREE,
    TOOL_MOVE_LEAF_TO_OTHER_STAGE,
    TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED,
    PRIORITY_TOKENS,
    TOOL_CANCEL_NODE_DEFERRAL,
    TOOL_CLAIM_PARENT_COVERAGE,
    TOOL_CLOSE_NODE_AS_LEGACY,
    TOOL_MARK_CITATION_AS_TAKEOVER,
    TOOL_DEFER_NODE_UNTIL,
    TOOL_SET_NODE_PRIORITY,
    TOOL_DECLARE_ROLES,
    TOOL_SPLIT_NODE_BY_CHUNKS,
    TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF,
)
from lncontextservice.surface.request_shape import (
    INTEGER,
    INTEGERS,
    RESPONSES,
    STRING,
    STRINGS,
    Field,
    RequestShape,
    shape_of,
)

# 문의 이름 — 거절이 «어느 문에서 났나»를 말하는 자리(응답의 ``tool``). 이름의
# 정본은 카탈로그의 상수다(:mod:`lncontext.interface_text`) — 표시용
# 사본을 따로 두지 않는 이유는 저장·표시가 갈릴 축이 없기 때문이다.
CREATE_DRAFT = TOOL_CREATE_DRAFT
COMMIT_DRAFT = TOOL_COMMIT_DRAFT
MODIFY_AND_COMMIT_DRAFT = TOOL_MODIFY_AND_COMMIT_DRAFT
COMMIT_DRAFT_AS_VERDICT = TOOL_COMMIT_DRAFT_AS_VERDICT
MODIFY_AND_COMMIT_DRAFT_AS_VERDICT = TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT
DISCARD_DRAFT = TOOL_DISCARD_DRAFT
MOVE_SUBTREE = TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED
MOVE_LEAF_TO_OTHER_STAGE = TOOL_MOVE_LEAF_TO_OTHER_STAGE
MOVE_CONCEPT_SUBTREE = TOOL_MOVE_CONCEPT_SUBTREE
SUPERSEDE = TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF
SPLIT = TOOL_SPLIT_NODE_BY_CHUNKS
MARK_FOLLOWUP = TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP
DECLARE_ROLES = TOOL_DECLARE_ROLES
CLAIM_PARENT_COVERAGE = TOOL_CLAIM_PARENT_COVERAGE
SET_NODE_PRIORITY = TOOL_SET_NODE_PRIORITY
DEFER_NODE_UNTIL = TOOL_DEFER_NODE_UNTIL
CANCEL_NODE_DEFERRAL = TOOL_CANCEL_NODE_DEFERRAL
CLOSE_NODE_AS_LEGACY = TOOL_CLOSE_NODE_AS_LEGACY
MARK_CITATION_AS_TAKEOVER = TOOL_MARK_CITATION_AS_TAKEOVER

DECISION_FIT_ARGUMENT_NAME = "decision_fit_by_no"
# 열린 reflection 의 결정 관련도. verdict 문은 이 둘을 선언하지 않는다.
RELEVANCE_TAG_ARGUMENT_NAME = "decision_relevance_tag"
RELEVANCE_DECISION_ARGUMENT_NAME = "relevance_decision_no"
_OPEN_REFLECTION_FIELDS = (
    Field(RELEVANCE_TAG_ARGUMENT_NAME, STRING,
          "for a reflection without a verdict: how directly its problem bears on a decision shown upstream "
          f"({'/'.join(DECISION_RELEVANCE_TOKENS)}); it orders the designer's work and closes nothing",
          vocabulary=DECISION_RELEVANCE_TOKENS),
    Field(RELEVANCE_DECISION_ARGUMENT_NAME, INTEGER,
          "with decision_unmet or within_decision: the decision it bears on, one of decision_fit_nos"),
)

# 계약 «예약 — 받는 것: 요지 · 본문 · 층 태그 · 파생 상위 번호».
def _create_draft_shape(body_max_chars: int) -> RequestShape:
    return shape_of(
    CREATE_DRAFT,
    Field("summary_text", STRING, "one-line summary", required=True,
          max_chars=GIST_MAX_CHARS, non_blank=True),
    Field("body_text", STRING, "self-contained prose body", required=True,
          max_chars=body_max_chars, divided_when_over=True, non_blank=True),
    Field("stage_name", STRING,
          "stage tag from the transition vocabulary", required=True,
          non_blank=True),
    Field("parent_no", INTEGER,
          f"derivation parent node number; pass {ROOT_NODE_NO} to stand at "
          "the top of the tree", required=True),
    # 이 초안이 대체할 자식. 상한을 지나치고, 확정이 그것을 물려야 선다.
    Field("replaces_no", INTEGER,
          "a current child of parent_no on this stage that this draft replaces; "
          "its commit must retire it in the same transaction"),
    # 새 concept이 확정 때 subtree째 데려갈 parent_no의 concept 자식들.
    Field("adopted_child_nos", INTEGERS,
          "concept children of parent_no that this new concept takes under it, each with "
          "its whole subtree, when it is committed", min_items=1),
    Field("author_text", STRING, "actor recorded on this revision"),
)

# 덮임 신고의 두 칸. 확정 문 넷과 claim_parent_coverage 가 같은 선언을 쓴다.
COVERS_PARENT_FIELD = Field(
    "covers_parent_tag", STRING,
    "report that this node covers its current parent: "
    f"{'/'.join(COVERAGE_SCOPE_TOKENS)}; omit for no report",
    vocabulary=COVERAGE_SCOPE_TOKENS,
)
REMAINING_SIBLINGS_FIELD = Field(
    "remaining_sibling_nos", INTEGERS,
    "with covers_parent_tag partial: the current siblings on this node's "
    "stage that carry the rest of the parent",
)

# 계약 «등록 — 예약 번호 · 파생 상위 · 인용 참조들 · 명시 병립 지정 · 히트
# 응답». 네 문이 공유하는 이 선언이 관계·배치 계약의 한 자리다. Field는 불변이라
# 같은 객체를 여러 RequestShape가 안전하게 나눈다.
# ★**대체 인자가 없다**: 등록이 남의 자리를 물리는 일을 겸하던 칸이
# 걷혔고, 대체는 supersede_node_by_newer_leaf 한 문이 진다.
_COMMIT_COMMON_FIELDS = (
    Field("parent_no", INTEGER,
          f"derivation parent node number; {ROOT_NODE_NO} stands at the top "
          "of the tree", required=True),
    Field("cited_nos", INTEGERS, "node numbers to cite explicitly"),
    # 대면에 안 뜬 형제에도 병립을 놓는 길. 뜻은 설계. 인용과 같은 꼴이고, 제시
    # 집합의 제한(R10)은 히트 응답에만 남는다(번호 지목은 답이 아니다).
    Field("sibling_complement_nos", INTEGERS,
          "existing siblings (same stage tag, same parent) that do not take up a property or component of the "
          "parent which this node takes up"),
    # 확정은 대면 번호마다의 관계 답(relation_tag_by_no)을 받지 않는다. 연결은 아래의 명시
    # 인자(cited_nos·sibling_complement_nos·followed_up_reflection_nos·replaces_no+replacement_reason_no)로만 남긴다.
    # 리뷰어 초안이 실은 상류 concept마다 이 리뷰가 그 concept에 맞는지.
    Field(DECISION_FIT_ARGUMENT_NAME, RESPONSES,
          "for a reflection draft, your answer for every upstream decision it showed "
          "{node number: "
          f"{'/'.join(DECISION_FIT_TOKENS)}}}: whether this review fits that decision",
          vocabulary=DECISION_FIT_TOKENS),
    # 이 항목이 결론을 이어받는 reflection들. 같은 호출의
    # cited_nos에도 있어야 하고, 그 인용에 결론 인수 역할 사건이 함께 눕는다.
    Field("followed_up_reflection_nos", INTEGERS,
          "reflection node numbers whose whole conclusion this node takes "
          "over; each must also be in cited_nos"),
    # 이 node가 제 부모를 덮었다는 신고. 같은 트랜잭션에 눕는다.
    COVERS_PARENT_FIELD,
    REMAINING_SIBLINGS_FIELD,
    # 이 node가 이어받는 옛 세대의 node들. 작업 축 node는 cited_nos에도
    # 있어야 하고, 세대는 인용 없이 이어받는다.
    Field("taken_over_nos", INTEGERS,
          "node numbers in a taken-over generation whose open work this node "
          "takes over; a work node must also be in cited_nos, a generation need not"),
    # 같은 세션이 방금 쓴 node를 이 확정이 대신한다는 신고.
    Field("supersedes_own_recent_no", INTEGER,
          "a node this same session committed under an hour ago, childless and "
          "on this node's stage, that this node replaces; it must also be in cited_nos"),
    # 초안이 밝힌 대체(replaces_no)를 이 근거로 물린다(integration도 된다).
    Field("replacement_reason_no", INTEGER,
          "the node on which this commit supersedes the node its draft named in replaces_no: "
          "an integration among its descendants or a reflection anywhere"),
    Field("author_text", STRING, "actor recorded on this revision"),
)

# 고쳐서 확정하는 두 문이 필수로 받는 확정 내용 셋 — 본문 상한은 그 저장소의 값이다.
def _commit_edited_fields(body_max_chars: int) -> Tuple[Field, ...]:
    return (
        Field("summary_text", STRING, "edited final summary", required=True,
              max_chars=GIST_MAX_CHARS, non_blank=True),
        Field("body_text", STRING, "edited final body", required=True,
              max_chars=body_max_chars, divided_when_over=True, non_blank=True),
        Field("stage_name", STRING, "edited stage name", required=True,
              non_blank=True),
    )

_DRAFT_NO_FIELD = Field(
    "draft_no", INTEGER, "draft number returned by create_draft",
    required=True,
)

# 판정으로 닫는 두 문은 판정 값 칸을 선언하지 않는다 — verdict의
# 값은 done 하나뿐이라 그 문으로 commit하는 것 자체가 완료 판정이고, 표면이 쓰기
# 어휘의 유일한 값을 싣는다. ``verdict_tag`` 를 보내면 형식층이 선언 밖 키로 거절한다.

# 호출 모드는 인자로 고르지 않는다. 각 문의 필수 인자
# 집합은 언제나 고정이고, 넷은 표면에서 같은 RegisterRequest로 합류한다.
COMMIT_DRAFT_SHAPE = shape_of(
    COMMIT_DRAFT,
    _DRAFT_NO_FIELD,
    *_COMMIT_COMMON_FIELDS,
    *_OPEN_REFLECTION_FIELDS,
)

def _modify_and_commit_draft_shape(body_max_chars: int) -> RequestShape:
    return shape_of(
        MODIFY_AND_COMMIT_DRAFT,
        _DRAFT_NO_FIELD,
        *_commit_edited_fields(body_max_chars),
        *_COMMIT_COMMON_FIELDS,
        *_OPEN_REFLECTION_FIELDS,
    )

COMMIT_DRAFT_AS_VERDICT_SHAPE = shape_of(
    COMMIT_DRAFT_AS_VERDICT,
    _DRAFT_NO_FIELD,
    *_COMMIT_COMMON_FIELDS,
)

def _modify_and_commit_draft_as_verdict_shape(body_max_chars: int) -> RequestShape:
    return shape_of(
        MODIFY_AND_COMMIT_DRAFT_AS_VERDICT,
        _DRAFT_NO_FIELD,
        *_commit_edited_fields(body_max_chars),
        *_COMMIT_COMMON_FIELDS,
    )


@dataclass(frozen=True)
class DraftTextShapes:
    """본문을 받는 세 문의 형식 — 그 저장소의 본문 상한으로 지어진다; 저장소 전의 광고는
    상한이 없다(``None``)."""

    body_max_chars: Optional[int]
    create_draft: RequestShape
    modify_and_commit_draft: RequestShape
    modify_and_commit_draft_as_verdict: RequestShape


def storeless_draft_text_shapes() -> DraftTextShapes:
    """저장소를 만나기 전의 광고가 쓰는 세 문의 형식 — body_text에 상한 수를 싣지 않는다.

    이 형식은 광고에만 쓰이고 호출을 받지 않는다: 실제 호출의 형식 검사는 그 세션의 저장소를 연 조립이
    :func:`draft_text_shapes` 로 그 저장소의 값으로 한다.
    """
    from dataclasses import replace

    def without_body_limit(shape: RequestShape) -> RequestShape:
        return RequestShape(shape.surface(), [
            replace(field, max_chars=None) if field.name == "body_text" else field
            for field in shape.fields()
        ])

    known = draft_text_shapes(BODY_MAX_CHARS_DEFAULT)
    return DraftTextShapes(
        None,
        without_body_limit(known.create_draft),
        without_body_limit(known.modify_and_commit_draft),
        without_body_limit(known.modify_and_commit_draft_as_verdict),
    )


@lru_cache(maxsize=None)
def draft_text_shapes(body_max_chars: int) -> DraftTextShapes:
    """본문 상한 *body_max_chars* 로 지은 세 문의 형식 — 같은 상한은 같은 한 벌이다.

    표면(:mod:`~lncontextservice.surface.write_surface`)이 받는 형식과 카탈로그가 광고하는 형식이 이 한 함수에서
    나와, 스키마의 ``maxLength`` 와 형식층의 거절이 같은 값을 말한다.
    """
    if isinstance(body_max_chars, bool) or not isinstance(body_max_chars, int) or body_max_chars < 1:
        raise ValueError(f"body_max_chars must be a positive integer, got {body_max_chars!r}")
    return DraftTextShapes(
        body_max_chars,
        _create_draft_shape(body_max_chars),
        _modify_and_commit_draft_shape(body_max_chars),
        _modify_and_commit_draft_as_verdict_shape(body_max_chars),
    )

def registration_doors(
    draft_no: int, parent_no: int, concept_nos: Sequence[int] = ()
) -> Dict[str, Any]:
    """예약 직후 고를 네 문 — 필수·선택 이름은 RequestShape가 정본이다.

    ★**바깥 키가 문의 이름 그대로다**: 옛 키(«그대로»·«고쳐서»)는
    부르는 쪽이 그 낱말을 다시 문 이름으로 옮겨야 했는데, 옮기는 자리가 곧
    틀리는 자리다. 고를 것과 부를 것이 같은 낱말이면 옮길 것이 없다.

    Qwen처럼 한 호출을 오래 숙고하는 호스트에서 거절 뒤 재시도는 큰 비용이다.
    도구 설명을 기억으로 재조립시키지 않고, 실제 번호와 현재 스키마를 예약 답에
    붙여 준다. ``arguments`` 는 **그대로 도구 호출의 arguments 자리에 복사할
    객체**다. 예약과 등록이 같은 이름(``parent_no``)으로 배치를 말하므로 이름을
    번역할 자리도 없다. 아직 채울 필수 인자와 선택 인자는 그 객체 밖의 이름
    목록으로 갈라, 메타데이터 컨테이너를 도구 인자로 보내는 오해를 막는다.
    편집할 본문은 가짜 문자열 자리표시자로 만들지 않는다.

    대면이 보인 번호에 관계 답을 요구하지 않는다 — 보인 번호는 대면 목록이 읽기로만
    나른다. 리뷰어 초안의 상류 결정 적합 답(*concept_nos*)만 필수로 옮겨 간다.
    """

    def _door(shape: RequestShape) -> Dict[str, Any]:
        known: Dict[str, Any] = {
            "draft_no": draft_no,
            "parent_no": parent_no,
        }
        required_to_add = [
            one for one in shape.required_names() if one not in known
        ]
        optional_to_add = [
            one for one in shape.optional_names() if one not in known
        ]
        # 리뷰어 초안이 상류 concept을 실었으면 적합 답도 필수다 — 번호는 decision_fit_nos 한 자리.
        if concept_nos and DECISION_FIT_ARGUMENT_NAME in optional_to_add:
            optional_to_add.remove(DECISION_FIT_ARGUMENT_NAME)
            required_to_add.append(DECISION_FIT_ARGUMENT_NAME)
        # 열린 reflection 은 결정 관련도도 답한다 — verdict 문에는 이 인자가 없다.
        if concept_nos and RELEVANCE_TAG_ARGUMENT_NAME in optional_to_add:
            optional_to_add.remove(RELEVANCE_TAG_ARGUMENT_NAME)
            required_to_add.append(RELEVANCE_TAG_ARGUMENT_NAME)
        door: Dict[str, Any] = {
            "arguments": known,
            "optional_argument_names": optional_to_add,
        }
        if required_to_add:
            door["required_argument_names"] = required_to_add
        return door

    # 인자 이름만 읽으므로 본문 상한과 상관없다 — 미설정 기본값으로 지은 꼴의 이름이 어느 상한의 꼴과도 같다.
    edited = draft_text_shapes(BODY_MAX_CHARS_DEFAULT)
    return {
        "commit_draft": _door(COMMIT_DRAFT_SHAPE),
        "modify_and_commit_draft": _door(edited.modify_and_commit_draft),
        "commit_draft_as_verdict": _door(
            COMMIT_DRAFT_AS_VERDICT_SHAPE
        ),
        "modify_and_commit_draft_as_verdict": _door(edited.modify_and_commit_draft_as_verdict),
    }

# 계약 «취소 — 예약 번호 · 사유».
DISCARD_DRAFT_SHAPE = shape_of(
    DISCARD_DRAFT,
    Field("draft_no", INTEGER, "draft number to discard", required=True),
    Field("reason_text", STRING,
          "reason code from the structured vocabulary", required=True,
          non_blank=True),
    Field("duplicate_of_no", INTEGER,
          f"required when reason_text is {CANCEL_ALREADY_COVERED}: the "
          "number of the node that already covers this"),
)

# «재배치 — 대상 번호 · 새 상위 번호 · 현행 본문».
# 근거 매듭 칸이 **없다** — 요구하면 삭제와 같은 교착이 재현된다(매듭을 세우려면
# 사다리를 채워야 하는데 그러면 «서브트리 매듭 0»이 그 자리에서 깨진다).
# ★``reason_text`` 는 **두 문 모두 필수**다 — 부모만 옮기든 층까지
# 바꾸든 이사에는 «왜»가 있고, 그것이 없으면 이력이 «누가 언제 옮겼다»까지만
# 말한다. 필수라 선언이 그대로 지고, 빈 문자열은
# :meth:`~lncontextservice.surface.write_surface.WriteSurface._relocation_reason` 이
# 문장으로 거절한다(선언은 «왔는가»만 보고 «비었는가»는 못 본다).
_MOVE_COMMON_FIELDS = (
    Field("node_no", INTEGER, "number of the node to move", required=True),
    Field("new_parent_no", INTEGER, "new derivation parent node number",
          required=True),
    Field("expected_body_text", STRING,
          "the current body exactly as you read it (CAS)", required=True,
          non_blank=True),
    Field("reason_text", STRING,
          "why it is being moved — free prose, required", required=True,
          non_blank=True),
    Field("author_text", STRING, "actor recorded on this revision"),
)

MOVE_SUBTREE_SHAPE = shape_of(MOVE_SUBTREE, *_MOVE_COMMON_FIELDS)

# ★«자리 = (부모, 층 태그)» 갈래 — 층까지 바꾸는 문에서만
# ``new_stage_tag`` 가 필수로 선다. 자식이 없는 잎에 한한다.
MOVE_LEAF_TO_OTHER_STAGE_SHAPE = shape_of(
    MOVE_LEAF_TO_OTHER_STAGE,
    *_MOVE_COMMON_FIELDS,
    Field("new_stage_name", STRING,
          "new stage tag, for when the node turns out to belong to another "
          "stage (a leaf with no children only)",
          required=True, non_blank=True),
)

# «컨셉 이동 — 컨셉 번호 · 새 부모(컨셉이나 세대) · 옮길 컨셉의 현행 본문 · 사유»
# (설계의 보완). 본문 대조는 옮길 컨셉 하나다 — 기존 subtree 이동 문과 같은 꼴.
MOVE_CONCEPT_SUBTREE_SHAPE = shape_of(
    MOVE_CONCEPT_SUBTREE,
    Field("concept_no", INTEGER,
          "number of the concept to move with its whole subtree",
          required=True),
    Field("new_parent_no", INTEGER,
          "a concept or a generation to hang it under", required=True),
    Field("expected_body_text", STRING,
          "the concept's current body exactly as you read it (CAS)",
          required=True, non_blank=True),
    Field("reason_text", STRING,
          "why it is being moved — free prose, required", required=True,
          non_blank=True),
    Field("author_text", STRING,
          "actor that sent this request — no revision is written, so it is "
          "only logged"),
)

# «대체 — 대상·후계 두 번호 · 두 현행 본문(CAS) · 근거».
# 양 끝이 다 이미 선 글이라 **CAS가 두 번**이다. 대상은 임의의 노드이고(자식이
# 있으면 그 자식들이 후계 아래로 이행한다), 후계는 **아직 자식이 없고 대상보다
# 나중에 태어난** 항목이면 된다 — 형제일 필요가 없다.
SUPERSEDE_SHAPE = shape_of(
    SUPERSEDE,
    Field("node_no", INTEGER,
          "number of the node to supersede — it need not be a leaf; its "
          "children migrate under the successor",
          required=True),
    Field("leaf_no", INTEGER,
          "number of the newer leaf that takes its place",
          required=True),
    Field("target_expected_body_text", STRING,
          "the target's current body exactly as you read it (CAS)",
          required=True, non_blank=True),
    Field("successor_expected_body_text", STRING,
          "the successor's current body exactly as you read it (CAS)",
          required=True, non_blank=True),
    Field("reason_no", INTEGER,
          "number of the closing node that called for this replacement, or "
          "of the proof node of its reconsideration chain",
          required=True),
    Field("author_text", STRING,
          "actor that sent this request — no revision is written, so it is "
          "only logged"),
)

# «split — 대상 번호 · 현행 본문(CAS) · part 둘». 선언은 중첩 객체를
# 두지 않으므로 두 part가 평평한 인자로 선다: 첫 part(후계)는 successor_, 둘째(형제)는
# sibling_ 접두다. 청크 열은 비지 않는다 — 한 part가 원문을 다 가지면 그것은
# 분할이 아니다.


def _split_part_fields(prefix: str, role: str) -> Sequence[Field]:
    return (
        Field(f"{prefix}_summary_text", STRING,
              f"summary of the {role}",
              required=True, max_chars=GIST_MAX_CHARS, non_blank=True),
        Field(f"{prefix}_addition_text", STRING,
              f"what you add to the {role}: its explanation, joins, fixes",
              required=True, non_blank=True),
        Field(f"{prefix}_chunk_texts", STRINGS,
              f"chunks of expected_body_text for the {role}, in body order",
              required=True, min_items=1),
        Field(f"{prefix}_child_nos", INTEGERS,
              f"current children of node_no that go under the {role}"),
    )


SPLIT_SHAPE = shape_of(
    SPLIT,
    Field("node_no", INTEGER,
          "number of the node to divide",
          required=True),
    Field("expected_body_text", STRING,
          "its current body exactly as you read it (CAS); the chunks are cut "
          "from this",
          required=True, non_blank=True),
    *_split_part_fields("successor", "first node, which takes node_no's place"),
    *_split_part_fields("sibling", "second node, node_no's new sibling"),
    Field("author_text", STRING,
          "actor that sent this request — written on both new nodes"),
)

# «이미 누운 인용에 결론 인수 역할 — 대상·후속 두 번호 · 두 현행 본문(CAS)».
# 새 간선을 만들지 않는 표시라 사유 칸이 없다 — 왜
# 이어받았는가는 후속 본문이 이미 말한다.
MARK_FOLLOWUP_SHAPE = shape_of(
    MARK_FOLLOWUP,
    Field("reflection_no", INTEGER,
          "number of the reflection whose conclusion is taken over",
          required=True),
    Field("followup_no", INTEGER,
          "number of the later node that already cites that reflection and "
          "takes over its whole conclusion",
          required=True),
    Field("reflection_expected_body_text", STRING,
          "the reflection's current body exactly as you read it (CAS)",
          required=True, non_blank=True),
    Field("followup_expected_body_text", STRING,
          "the follow-up's current body exactly as you read it (CAS)",
          required=True, non_blank=True),
    Field("author_text", STRING,
          "actor that sent this request — no revision is written, so it is "
          "only logged"),
)

# 호출자의 역할 — 저장소의 node 를 바꾸지 않는 세션 상태다.
DECLARE_ROLES_SHAPE = shape_of(
    DECLARE_ROLES,
    Field("role_names", STRINGS,
          "the roles this caller takes; an empty list leaves it without a role",
          required=True),
)


# 이미 누운 node에 덮임 신고를 다는 문. 확정 문의 두 칸과 같은 선언이되
# 여기서는 범위가 필수다(신고가 이 문의 일 전부다).
CLAIM_PARENT_COVERAGE_SHAPE = shape_of(
    CLAIM_PARENT_COVERAGE,
    Field("node_no", INTEGER,
          "the node that covers its current parent", required=True),
    Field("covers_parent_tag", STRING,
          f"{'/'.join(COVERAGE_SCOPE_TOKENS)}: whether this node covers all of "
          "its parent or leaves the rest to named siblings",
          required=True, vocabulary=COVERAGE_SCOPE_TOKENS),
    REMAINING_SIBLINGS_FIELD,
    Field("author_text", STRING,
          "actor that sent this request — no revision is written, so it is "
          "only logged"),
)

# 우선순위 사건 하나.
SET_NODE_PRIORITY_SHAPE = shape_of(
    SET_NODE_PRIORITY,
    Field("node_no", INTEGER, "the node whose priority is set", required=True),
    Field("priority_tag", STRING,
          f"{'/'.join(PRIORITY_TOKENS)}; it holds for the node and the nodes "
          "under it that carry none of their own",
          required=True, vocabulary=PRIORITY_TOKENS),
)

# 먼저 할 것을 걸고 푸는 두 문. 인자는 같은 꼴이다.
_DEFERRAL_FIELDS = (
    Field("node_no", INTEGER,
          "the node that waits (with everything under it)", required=True),
    Field("first_nos", INTEGERS,
          "the nodes that must be done first", required=True),
)
DEFER_NODE_UNTIL_SHAPE = shape_of(DEFER_NODE_UNTIL, *_DEFERRAL_FIELDS)
CANCEL_NODE_DEFERRAL_SHAPE = shape_of(CANCEL_NODE_DEFERRAL, *_DEFERRAL_FIELDS)

# legacy 세대의 열린 node 하나를 사유와 함께 닫는 문.
CLOSE_NODE_AS_LEGACY_SHAPE = shape_of(
    CLOSE_NODE_AS_LEGACY,
    Field("node_no", INTEGER,
          "an open work node in a taken-over generation", required=True),
    Field("reason_text", STRING,
          "why this old work is closed rather than taken over", required=True,
          non_blank=True),
)

# 이미 누운 인용에 이어받기를 다는 문.
MARK_CITATION_AS_TAKEOVER_SHAPE = shape_of(
    MARK_CITATION_AS_TAKEOVER,
    Field("node_no", INTEGER,
          "the newer node that cites cited_no and takes it over", required=True),
    Field("cited_no", INTEGER,
          "the older node it takes over", required=True),
)
