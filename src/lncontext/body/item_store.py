"""ItemStore — 항목 판 열의 창구.

**저장과 조회만 한다.** 쓰기 검증 전수는 WriteValidator의 몫이고, 여기서 도는
판단은 저장 형태가 이미 지고 있는 무결성뿐이다 — 판단이 두 자리에 살면 한 벌이
낡아도 아무 표면이 말하지 않는다. 그래서 «지어낸 관용»도 없다: 32바이트가 아닌
digest, 어휘 밖 동사는 조용히 고치지 않고 loud raise 한다.

두 창구가 한 열에서 갈린다:

- **현행(head)** = 그 번호의 최대 ``birth`` 판. ``verb=delete`` 면 «삭제됨»이라
  :meth:`current` 가 ``None`` 을 준다 — 현행 창구가 읽는 투영에 과거 판이 행으로
  존재하지 않는 것은 규칙이 아니라 구조다.
- **이력** = :meth:`versions` · :meth:`revision_at` (두 단계의 재료).

★**커밋하지 않는다.** 검증과 쓰기가 한 트랜잭션이어야 하므로(«부분 성공
= 번호는 소모됐는데 항목이 없다 — 금지») 트랜잭션의 경계는 op(2b)가 소유한다.

"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from typing import Any, Dict, Optional, Sequence, Tuple

from lncontext.body.item_revision import ItemRevision
from lncontext.body.period_clause import period_clause
from lncontext.body.revision_meta import RevisionMeta
from lncontext.body.schema import REVISION_VERBS, ROOT_BIRTH, STRUCTURED_SPEC_TABLE
from lncontext.body.stage_id import StageId, optional_stage_id
from lncontext.store.birth import Birth
from lncontext.store.sqlite_database import QUERY_ARGUMENT_CHUNK

logger = logging.getLogger(__name__)

_COLUMNS = (
    "birth, item_no, ordinal, verb, stage_id, gist, body, body_digest,"
    " knot_ref, disposition, captured_at, actor, note, caller_key"
)
_DIGEST_BYTES = 32


class ItemStore:
    """판 열의 append와 그 위의 조회 — 판단은 아무것도 하지 않는다."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    # ------------------------------------------------------------------ 쓰기

    def append_revision(
        self,
        birth: Birth,
        item_no: int,
        verb: str,
        gist: str,
        body: str,
        body_digest: bytes,
        captured_at: float,
        actor: Optional[str] = None,
        stage_tag: Optional[str] = None,
        knot_ref: Optional[int] = None,
        disposition: Optional[str] = None,
        note: Optional[str] = None,
        caller_key: Optional[str] = None,
    ) -> ItemRevision:
        """판 하나를 눕히고 그 줄을 돌려준다. 판 서수는 이 열이 센다.

        *birth* 는 인자다 — 발급은 op 층의 :class:`BirthIssuer` 몫이고, 이
        열은 받은 정체성을 적을 뿐이다. 판 서수(``ordinal``)만은 여기서 세는데,
        그건 판단이 아니라 «이 열의 다음 자리»라는 저장 사실이고 ``(item_no,
        ordinal)`` UNIQUE 가 경합을 loud 하게 잡는다.

        *body_digest* 도 인자다 — ``delete`` 판은 직전 현행의 digest를 승계하므로
        본문에서 항상 유도되지 않는다. 본문에서 뜨는 경우의 계산은
        :meth:`digest_of` 한 자리에만 산다.

        *note* 는 ``retag`` 판의 **사유**다 — 결손·오적재는 저장 형태의
        CHECK가 잡는다(재분류에는 필수·다른 판에는 금지). 여기서 미리 판정하지
        않는 것은 이 열의 규율이다: 판단이 두 자리에 살면 한 벌이 낡는다.

        *caller_key* 는 그 판을 쓴 호출의 호출자 key 다 — 부르는 쪽이
        정해 넘기고, 이 열은 받은 값을 적을 뿐이다(*actor* 와 따로).
        """
        if verb not in REVISION_VERBS:
            raise ValueError(
                f"revision verb outside the vocabulary: {verb!r} — allowed "
                f"verbs {tuple(REVISION_VERBS)}"
            )
        if len(body_digest) != _DIGEST_BYTES:
            raise ValueError(
                "body_digest has to be the untruncated sha256 of the body, "
                f"{_DIGEST_BYTES} bytes — got {len(body_digest)} bytes"
            )
        ordinal = self._next_ordinal(item_no)
        row = (
            birth.ordinal_for_storage(),
            item_no,
            ordinal,
            verb,
            stage_tag,
            gist,
            body,
            body_digest,
            knot_ref,
            disposition,
            captured_at,
            actor,
            note,
            caller_key,
        )
        self._insert(row)
        logger.debug(
            "revision append — node %d · revision %d · verb %s · stage tag "
            "%r · reason node %r · verdict %r · reason %r · caller %r",
            item_no,
            ordinal,
            verb,
            stage_tag,
            knot_ref,
            disposition,
            note,
            caller_key,
        )
        return ItemRevision(
            birth=birth,
            item_no=item_no,
            ordinal=ordinal,
            verb=verb,
            stage_tag=stage_tag,
            gist=gist,
            body=body,
            body_digest=body_digest,
            knot_ref=knot_ref,
            disposition=disposition,
            captured_at=captured_at,
            actor=actor,
            note=note,
            caller_key=caller_key,
        )

    @staticmethod
    def digest_of(body: str) -> bytes:
        """본문의 무절단 sha256 — **정규화 없음**(CAS 기둥).

        CAS 대조가 이 함수 하나를 쓰고 저장도 이 값을 적는다. 정규화를 끼우면
        «읽은 것과 같은가»가 «비슷한가»로 조용히 바뀐다.
        """
        return hashlib.sha256(body.encode("utf-8")).digest()

    # ------------------------------------------------------------------ 조회

    def head(self, item_no: int) -> Optional[ItemRevision]:
        """그 번호의 최대 ``birth`` 판 — 삭제 판일 수도 있다."""
        return self._one(
            f"SELECT {_COLUMNS} FROM item_revision WHERE item_no = ?"
            " ORDER BY birth DESC LIMIT 1",
            (item_no,),
        )

    def put_structured_spec(self, node_no: int, revision_ordinal: int, kind_tag: str, spec_json: str) -> None:
        """그 판의 구조화 명세 한 줄 — 같은 판에 둘째 줄은 기본 키가 막는다(loud).
        """
        self._connection.execute(
            f"INSERT INTO {STRUCTURED_SPEC_TABLE} (node_no, revision_ordinal, kind_tag, spec_json) VALUES (?, ?, ?, ?)",
            (node_no, revision_ordinal, kind_tag, spec_json),
        )
        logger.debug("structured spec laid — node %d revision %d kind %s", node_no, revision_ordinal, kind_tag)

    def current_structured_specs(self, node_nos: Sequence[int]) -> Dict[int, Tuple[str, str]]:
        """번호마다 현행 판(head)의 구조화 명세 ``(kind_tag, spec_json)`` — 명세가 없는 판의 번호는 빠진다."""
        found: Dict[int, Tuple[str, str]] = {}
        numbers = sorted(set(node_nos))
        for start in range(0, len(numbers), QUERY_ARGUMENT_CHUNK):
            batch = numbers[start:start + QUERY_ARGUMENT_CHUNK]
            marks = ", ".join("?" for _ in batch)
            rows = self._connection.execute(
                f"SELECT s.node_no, s.kind_tag, s.spec_json FROM {STRUCTURED_SPEC_TABLE} s"
                " JOIN item_revision r ON r.item_no = s.node_no AND r.ordinal = s.revision_ordinal"
                f" WHERE s.node_no IN ({marks})"
                " AND r.birth = (SELECT MAX(birth) FROM item_revision WHERE item_no = s.node_no)",
                batch,
            )
            for node_no, kind_tag, spec_json in rows:
                found[int(node_no)] = (str(kind_tag), str(spec_json))
        return found

    def current(self, item_no: int) -> Optional[ItemRevision]:
        """현행 — head가 삭제 판이면 ``None``(현행 창구에서 사라진다)."""
        head = self.head(item_no)
        if head is None or head.is_deletion():
            return None
        return head

    def versions(self, item_no: int) -> Tuple[ItemRevision, ...]:
        """판 전량·서수 순 — 이력열람 1단계의 구조 전수 재료.

        예산 축이 없다(판 한 줄이 상수 크기라 전수가 유계다) — 자르지 않는다.
        """
        return self._many(
            f"SELECT {_COLUMNS} FROM item_revision WHERE item_no = ?"
            " ORDER BY ordinal",
            (item_no,),
        )

    def revision_at(
        self, item_no: int, ordinal: int
    ) -> Optional[ItemRevision]:
        """(번호 + 판 서수) 좌표의 그때-판(2단계).

        범위 밖이면 ``None`` — **가까운 판으로 갈아끼우지 않는다**. 총 판
        수를 동반한 거절(R-VERSION-ORD)의 조립은 표면의 몫이다.
        """
        return self._one(
            f"SELECT {_COLUMNS} FROM item_revision"
            " WHERE item_no = ? AND ordinal = ?",
            (item_no, ordinal),
        )

    def recent_revisions(
        self,
        limit: int,
        after: Optional[float] = None,
        before: Optional[float] = None,
    ) -> Tuple[ItemRevision, ...]:
        """저장소 **전체**에서 가장 최근 판 *limit* 개(시각 역순) — 최근활동의 재료.

        번호를 모르는 자가 «마지막에 무엇이 움직였나»를 묻는 문(의 시각 축
        창구)이 쓴다. 항목 축이 없으므로 삭제 판·재분류 판·물러난 항목의 판도
        그대로 들어온다 — 이 열의 축은 검색 가능성이 아니라 시각이다.

        *after*·*before* 는 그 시각 창을 **질의에** 싣는다(``[after, before)`` 반개구간 · 안 주면 그쪽이 열려 무한). 뜬 뒤에 거르지
        않는 이유는 그러면 창 안에 있으나 최근 *limit* 개 밖인 판이 통째로
        사라지기 때문이다.

        같은 시각의 차례는 ``birth`` 가 가른다(쓰기의 직렬화가 준 발급 순서 —
        프로세스 안은 라이터 큐, 프로세스 사이는 파일 잠금).
        전수를 뜨지 않는 것이 요점이다: 병합할 상대쪽도 최근 *limit* 개면
        둘을 합쳐 고른 상위 *limit* 개가 전체의 상위 *limit* 개와 같다.
        """
        clause, bounds = period_clause("captured_at", after, before)
        return self._many(
            f"SELECT {_COLUMNS} FROM item_revision{clause}"
            " ORDER BY captured_at DESC, birth DESC LIMIT ?",
            (*bounds, limit),
        )

    def latest_birth(self) -> int:
        """판 열에 누운 **최대 birth**(빈 열이면 0) — 색인 커서의 눈금.

        ``birth`` 는 판 열의 단조 순번이다(PK·발급이 단조) — 그래서 «이 값 뒤에
        누운 것»이라는 물음 하나가 «내가 아직 안 본 판 전량»을 정확히 가른다.
        색인 커서(:class:`~lncontextservice.surface.index_catchup.IndexCatchup`)의
        초기값이 이 수이고, 그 뒤로는 본 것의 최대가 커서가 된다.
        """
        row = self._connection.execute(
            "SELECT MAX(birth) FROM item_revision"
        ).fetchone()
        return 0 if row is None or row[0] is None else int(row[0])

    def births(self) -> Dict[int, Tuple[int, int]]:
        """node 마다 (첫 판의 birth, 마지막 판의 birth) — 언제 섰고 언제 마지막으로 바뀌었나를 한 번에 읽는다."""
        return {
            int(row[0]): (int(row[1]), int(row[2]))
            for row in self._connection.execute(
                "SELECT item_no, MIN(birth), MAX(birth) FROM item_revision GROUP BY item_no"
            )
        }

    def recent_birth_nos(self, limit: int) -> Tuple[int, ...]:
        """판의 ``birth`` 가 가장 최근인 node부터 번호를 **중복 없이** *limit* 개.

        저장소 전체의 쓰기를 판 기록에서 계산한다 — 세션이 쓴 목록이 없을 때 TODO 지도가
        훑는 재료다. 한 node의 여러 판은 그중 가장 최근 ``birth`` 하나로 선다. 루트는
        관측된 쓰기가 아니라 부트스트랩 상수라 내지 않는다. 열린 것·현행인 것을 거르는
        일은 부르는 쪽(지도)의 몫이다 — 이 창구는 판 기록의 순서만 답한다.
        """
        if limit < 1:
            raise ValueError(f"limit has to be 1 or more: {limit}")
        rows = self._connection.execute(
            "SELECT item_no, MAX(birth) AS latest FROM item_revision"
            " WHERE birth > ? GROUP BY item_no ORDER BY latest DESC LIMIT ?",
            (ROOT_BIRTH, limit),
        ).fetchall()
        return tuple(int(row[0]) for row in rows)

    def revisions_of_sessions(
        self, session_keys: Sequence[str], joint: str
    ) -> Tuple[ItemRevision, ...]:
        """그 세션들이 쓴 판 전량(``birth`` 순) — 리셋-인계가 «쓴 node»를 읽는 재료.

        판의 ``caller_key`` 가 *session_keys* 가운데 하나와 같거나, 그 뒤에 *joint*
        (서브에이전트 접합부)가 붙은 판이다 — 서브에이전트의 쓰기도 그 세션의 것이다.
        세션 목록이 아니라 판 열이 답하므로 저장소와 사본 어디서든 같다.
        """
        if not session_keys:
            return ()
        clause = " OR ".join("caller_key = ? OR substr(caller_key, 1, ?) = ?" for _ in session_keys)
        params: list[Any] = []
        for key in session_keys:
            prefix = f"{key}{joint}"
            params += [key, len(prefix), prefix]
        return self._many(
            f"SELECT {_COLUMNS} FROM item_revision WHERE caller_key IS NOT NULL AND ({clause})"
            " ORDER BY birth",
            tuple(params),
        )

    def items_touched_after(self, birth: int) -> Tuple[Tuple[int, ...], int]:
        """*birth* 뒤에 판이 누운 **항목 번호들**과 **새 커서**(그 최대 birth).

        색인 커서(:class:`~lncontextservice.surface.index_catchup.IndexCatchup`)가 읽는
        자리다 — 형제 프로세스가 눕힌 신규 항목·수정 판·재분류 판·삭제 판이 한
        길로 들어온다(설계 «커서 뒤 행을 읽어 편입하고 전진»). 판이
        아니라 **번호**를 주는 이유는 소비가 그렇기 때문이다: 색인에 앉는 것은
        언제나 그 번호의 **현행**이지 방금 누운 판이 아니다(한 진입에 판이 둘
        누웠으면 앉힐 것은 하나다).

        새 커서를 **여기서** 함께 주는 것도 같은 결이다 — 커서의 눈금은 저장
        형태의 정수(``birth``)이고, 그 정수는 이 SQL 경계 안에 산다.

        빈 결과면 ``(, birth)`` — 커서가 그 자리에 머문다. 예산 축이 없다: 이
        열은 커서 뒤로 좁혀져 있어 «지난 진입 이후 누운 것»만큼만 크고, 잘라
        내면 커서 전진이 그 자리에서 거짓말이 된다.
        """
        rows = self._connection.execute(
            "SELECT item_no, birth FROM item_revision"
            " WHERE birth > ? ORDER BY birth",
            (birth,),
        ).fetchall()
        if not rows:
            return (), birth
        seen: Dict[int, None] = {}
        for item_no, _ in rows:
            seen[int(item_no)] = None
        return tuple(seen), int(rows[-1][1])

    def revision_total(self) -> int:
        """저장소가 든 판의 총수 — 최근활동의 경계의 진술이 싣는 계수.

        «몇 줄을 실었나»만 말하면 그 뒤가 얼마나 남았는지가 조용해진다.
        """
        row = self._connection.execute(
            "SELECT COUNT(*) FROM item_revision"
        ).fetchone()
        return 0 if row is None else int(row[0])

    def tagged_revision_before(
        self, item_no: int, ordinal: int
    ) -> Optional[ItemRevision]:
        """*ordinal* **앞에서** 층 태그를 말한 마지막 판 — 재분류의 «옛 태그».

        :meth:`latest_tagged_revision` 이 열 전체의 현행 태그를 주는 것과 달리
        이쪽은 좌표 하나 이전을 본다. 판 열 전수를 읽는 창구는 훑으며 들고 가면
        되지만, 최근만 읽는 창구는 그 판 하나의 옛 태그를 되물어야 한다 —
        없으면 «옛 태그를 읽을 수 없다»가 정직한 답이고 지어내지 않는다.
        """
        return self._one(
            f"SELECT {_COLUMNS} FROM item_revision"
            " WHERE item_no = ? AND ordinal < ? AND stage_id IS NOT NULL"
            " ORDER BY ordinal DESC LIMIT 1",
            (item_no, ordinal),
        )

    def latest_stage_tags(self) -> Dict[int, StageId]:
        """항목마다 층 태그를 실은 마지막 판의 태그 전량 — :meth:`latest_tagged_revision`
        의 한 번 읽기 꼴(설계의 계산 재료)."""
        return {
            int(row[0]): StageId(str(row[1]))
            for row in self._connection.execute(
                "SELECT r.item_no, r.stage_id FROM item_revision r JOIN"
                " (SELECT item_no, MAX(ordinal) AS ordinal FROM item_revision"
                "  WHERE stage_id IS NOT NULL GROUP BY item_no) t"
                " ON r.item_no = t.item_no AND r.ordinal = t.ordinal"
            )
        }

    def latest_tagged_revision(self, item_no: int) -> Optional[ItemRevision]:
        """층 태그를 실은 **마지막** 판 — 태그의 현행 값.

        판이 하나뿐인 항목에서는 출생 판이고(지금까지의 전부), 재분류를 지난
        항목에서는 그 재분류 판이다. «판 1을 읽는다»로 두면 재분류가 저장에는
        누웠는데 어느 표면도 새 태그를 안 보는 **조용한 반쪽**이 된다 — 그래서
        태그의 읽기 자리를 열 전체로 넓힌다(``stage_id`` 칸은 태그를 싣는 판에만
        차 있으므로 조건 하나가 곧 «태그를 말한 마지막 판»이다).
        """
        return self._one(
            f"SELECT {_COLUMNS} FROM item_revision"
            " WHERE item_no = ? AND stage_id IS NOT NULL"
            " ORDER BY ordinal DESC LIMIT 1",
            (item_no,),
        )

    def revision_by_digest(
        self, item_no: int, body_digest: bytes
    ) -> Optional[ItemRevision]:
        """그 digest를 가진 판 — CAS 불일치의 **진단** 재료(첫 기둥).

        «당신이 읽은 것은 판 r_k·그 뒤 m판»을 말하려면 어느 판이었는지가
        필요하다. 어느 판과도 불일치면 ``None`` — 그건 «읽지 않고 지어냄»이라
        다른 병·다른 문구다. 같은 본문으로 되돌린 판이 둘이면 **최신 쪽**을
        준다(그 독자가 가장 늦게 읽었다는 해석이 m을 과장하지 않는다 · 잠정).
        """
        return self._one(
            f"SELECT {_COLUMNS} FROM item_revision"
            " WHERE item_no = ? AND body_digest = ?"
            " ORDER BY ordinal DESC LIMIT 1",
            (item_no, body_digest),
        )

    def revisions_grounded_on(self, knot_no: int) -> Tuple[ItemRevision, ...]:
        """그 매듭을 근거로 눕은 판 전량 — ``knot_ref`` 역참조(다섯째).

        검수 자리가 옛↔새 diff를 자동 표면화하는 유일한 재료다. 색인이 판 열과
        함께 서 있어야 소급 구축이 필요 없다.
        """
        return self._many(
            f"SELECT {_COLUMNS} FROM item_revision WHERE knot_ref = ?"
            " ORDER BY birth",
            (knot_no,),
        )

    def revision_meta(self, item_no: int) -> Optional[RevisionMeta]:
        """판 수·최종 개정 시각·최종 근거 매듭 — 핀포인트의 «수정 이력».

        «최종»은 마지막 판이다(add 하나뿐이면 그 add). 최종 근거 매듭은 매듭을
        단 판 중 가장 나중 것이고, 개정이 없으면 ``None`` 이다. 번호가 아예 없는
        항목은 ``None`` — «없음»과 «판 0»을 섞지 않는다.
        """
        row = self._connection.execute(
            "SELECT COUNT(*) FROM item_revision WHERE item_no = ?",
            (item_no,),
        ).fetchone()
        count = int(row[0]) if row is not None else 0
        if count == 0:
            return None
        # 번호와 메타만 쓰는 읽기라 key 열만 읽는다.
        latest = self._connection.execute(
            "SELECT captured_at FROM item_revision WHERE item_no = ?"
            " ORDER BY birth DESC LIMIT 1",
            (item_no,),
        ).fetchone()
        grounded = self._connection.execute(
            "SELECT knot_ref FROM item_revision"
            " WHERE item_no = ? AND knot_ref IS NOT NULL"
            " ORDER BY ordinal DESC LIMIT 1",
            (item_no,),
        ).fetchone()
        return RevisionMeta(
            item_no=item_no,
            revision_count=count,
            latest_captured_at=float(latest[0]),
            latest_knot_ref=None if grounded is None else int(grounded[0]),
        )

    # ------------------------------------------------------------------ 내부

    def _insert(self, row: Tuple[Any, ...]) -> None:
        self._connection.execute(
            f"INSERT INTO item_revision ({_COLUMNS})"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            row,
        )

    def _next_ordinal(self, item_no: int) -> int:
        row = self._connection.execute(
            "SELECT MAX(ordinal) FROM item_revision WHERE item_no = ?",
            (item_no,),
        ).fetchone()
        largest = int(row[0]) if row is not None and row[0] is not None else 0
        return largest + 1

    def _one(
        self, sql: str, params: Sequence[Any]
    ) -> Optional[ItemRevision]:
        row = self._connection.execute(sql, tuple(params)).fetchone()
        return None if row is None else self._revision(row)

    def _many(
        self, sql: str, params: Sequence[Any]
    ) -> Tuple[ItemRevision, ...]:
        rows = self._connection.execute(sql, tuple(params)).fetchall()
        return tuple(self._revision(row) for row in rows)

    def _revision(self, row: Sequence[Any]) -> ItemRevision:
        return ItemRevision(
            birth=Birth(int(row[0])),
            item_no=int(row[1]),
            ordinal=int(row[2]),
            verb=str(row[3]),
            stage_tag=optional_stage_id(row[4]),
            gist=str(row[5]),
            body=str(row[6]),
            body_digest=bytes(row[7]),
            knot_ref=None if row[8] is None else int(row[8]),
            disposition=None if row[9] is None else str(row[9]),
            captured_at=float(row[10]),
            actor=None if row[11] is None else str(row[11]),
            note=None if row[12] is None else str(row[12]),
            caller_key=None if row[13] is None else str(row[13]),
        )
