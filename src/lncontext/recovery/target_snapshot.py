"""TargetSnapshot — 계획이 본 **대상의 지금**.

계획기는 대상을 읽기 연결로 한 번 훑어 넷을 든다: 지문(사건 열의 끝·번호 공간) ·
이 출처의 기존 대응(같은 원본이 이미 편입됐는가) · 검색 가능 현행의 텍스트(의미
비교의 상대) · 첫 판 digest 로 찾는 이력(동일 원본 대조의 상대). 넷 다 이 객체
안에서 굳고, 적용은 지문만 다시 읽어 «계획이 본 대상이 지금의 대상인가»를 묻는다.

★**어휘도 대상의 것이다**: 층 태그·처분은 대상의 :class:`~lncontext.body.
process_definition.ProcessDefinition` 이 정한다 — 원본이 다른 사슬로 살았으면 그
태그는 여기서 «어휘 밖»이고, 그 판단은 계획기가 결함으로 낸다.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.item_revision import ItemRevision
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.recovery_store import ProvenanceRow, TargetFingerprint
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.interface_text import STATE_RESOLVED

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TargetNode:
    """대상의 항목 하나 — 계획기가 보는 만큼만."""

    item_no: int
    stage_tag: Optional[str]
    gist: str
    body: str
    history: Tuple[Tuple[object, ...], ...]  # 판마다 history_key 와 같은 꼴
    parent_no: Optional[int]
    resolved: bool
    # 이 항목에서 나가는 관계 — 동일 이력 대조의 둘째 재료. 생성 부모,
    # 인용(대상·그때-판), 병립(상대·속성·근거), 이행(옛·새 부모·사유·근거 쌍·이유).
    born_parent_no: Optional[int] = None
    citations: Tuple[Tuple[int, int], ...] = ()
    parallels: Tuple[Tuple[int, str, Optional[int]], ...] = ()
    migrations: Tuple[Tuple[int, int, str, Optional[int], Optional[int], Optional[str]], ...] = ()
    # 이 항목이 답한 related 연결(대상·그때-판) — 인용과 같은 꼴로 견준다.
    related: Tuple[Tuple[int, int], ...] = ()
    # 검색 가능 현행인가 — 자식 상한이 세는 자식.
    searchable: bool = False


class TargetSnapshot:
    """읽기 연결로 한 번 찍은 대상 — 그 뒤의 물음은 메모리 위다."""

    def __init__(
        self,
        fingerprint: TargetFingerprint,
        process_definition: ProcessDefinition,
        nodes: Dict[int, TargetNode],
        provenance: Tuple[ProvenanceRow, ...],
    ) -> None:
        self._fingerprint = fingerprint
        self._process = process_definition
        self._nodes = nodes
        self._provenance = provenance
        self._by_first_digest: Dict[str, Tuple[int, ...]] = {}
        for no, node in nodes.items():
            if node.history:
                first = str(node.history[0][4])
                self._by_first_digest.setdefault(first, ())
                self._by_first_digest[first] = (*self._by_first_digest[first], no)

    @classmethod
    def read(cls, ctx: BodyContext, source_id: str) -> "TargetSnapshot":
        """읽기 봉투 하나 → 스냅샷. 지문을 **먼저** 읽는다 — 그 뒤의 읽기는 그 지문 안이다."""
        recovery = ctx.recovery()
        fingerprint = recovery.fingerprint()
        items = ctx.items()
        edges = ctx.edges()
        tree = ctx.tree_state()
        nodes: Dict[int, TargetNode] = {}
        current_rows = SearchableCorpus(ctx).rows()
        # 검색 가능 현행 밖(삭제·물러남)의 항목도 이력 대조의 상대다 — 루트 아래 전량.
        for no in edges.descendants_current(ROOT_ITEM_NO):
            versions = items.versions(no)
            if not versions:
                continue
            current = current_rows.get(no)
            pair = edges.derivation_of(no)
            state = tree.row_of(no)
            nodes[no] = TargetNode(
                item_no=no,
                stage_tag=ctx.projection().stage_tag_of(no),
                gist=current.gist if current else "",
                body=current.body if current else "",
                history=tuple(_history_key(one) for one in versions),
                parent_no=None if pair is None else pair.current_parent,
                resolved=state is not None and state.state == STATE_RESOLVED,
                born_parent_no=None if pair is None else pair.born_parent,
                citations=tuple(
                    sorted((one.to_no, one.target_ordinal) for one in edges.citations_from(no))
                ),
                parallels=tuple(
                    sorted(
                        ((one.to_no, one.attr, one.ground_knot) for one in edges.parallels_from(no)),
                        key=lambda item: (item[0], item[1], item[2] if item[2] is not None else -1),
                    )
                ),
                migrations=tuple(
                    (one.old_parent, one.new_parent, one.cause, one.ground_from, one.ground_to, one.reason)
                    for one in edges.migrations_of(no)
                ),
                related=tuple(
                    sorted(
                        (one.to_no, one.target_ordinal)
                        for one in edges.related_links_of(no)
                        if one.from_no == no
                    )
                ),
                searchable=current is not None,
            )
        snapshot = cls(
            fingerprint,
            ctx.process_definition(),
            nodes,
            recovery.provenance_of_source(source_id),
        )
        logger.info(
            "recovery target read — %d nodes · largest number %d · %d prior "
            "correspondences of source %s",
            len(nodes),
            fingerprint.largest_number,
            len(snapshot._provenance),
            source_id,
        )
        return snapshot

    def with_process(self, process_definition: ProcessDefinition) -> "TargetSnapshot":
        """같은 대상을, 정의가 더해진 뒤의 표로 본 것 — 계획이 더하는 chain 의 판정."""
        seen = copy.copy(self)
        seen._process = process_definition
        return seen

    # ------------------------------------------------------------ 조회

    def fingerprint(self) -> TargetFingerprint:
        return self._fingerprint

    def process_definition(self) -> ProcessDefinition:
        return self._process

    def node(self, item_no: int) -> Optional[TargetNode]:
        return self._nodes.get(item_no)

    def has_node(self, item_no: int) -> bool:
        return item_no == ROOT_ITEM_NO or item_no in self._nodes

    def searchable_texts(self) -> Dict[int, Tuple[str, str]]:
        """의미 비교의 상대 — 번호 → (요지, 본문). 삭제·물러남은 뺀다."""
        return {
            no: (node.gist, node.body)
            for no, node in self._nodes.items()
            if node.gist or node.body
        }

    def provenance(self) -> Tuple[ProvenanceRow, ...]:
        return self._provenance

    def identical_counterparts(self, first_digest: str) -> Tuple[int, ...]:
        """첫 판의 digest 가 같은 대상 항목들 — 동일 이력 대조의 후보."""
        return self._by_first_digest.get(first_digest, ())

    def same_stage_children(self, parent_no: int, stage_tag: str) -> Tuple[int, ...]:
        """부모 아래 *stage_tag* 인 검색 가능 현행 자식 — 스냅숏의 상한 셈, 번호 차례."""
        return tuple(sorted(
            no for no, node in self._nodes.items()
            if node.parent_no == parent_no and node.stage_tag == stage_tag and node.searchable
        ))

    def stage_tag_of(self, item_no: int) -> Optional[str]:
        if item_no == ROOT_ITEM_NO:
            return self._process.root_tag()
        node = self._nodes.get(item_no)
        return None if node is None else node.stage_tag


def _history_key(one: ItemRevision) -> Tuple[object, ...]:
    """원본의 :meth:`~lncontext.recovery.source_snapshot.SourceRevision.history_key` 와 같은 꼴."""
    return (
        one.ordinal,
        one.verb,
        one.stage_tag,
        one.gist,
        one.body_digest.hex(),
        one.disposition,
        one.note,
    )
