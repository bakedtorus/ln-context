"""project_message_doors — 프로젝트 사이 메시지의 문 넷.

``send_project_message`` 는 자기 저장소의 보낸 함(:mod:`~lncontext.body.project_message`)에 한 줄을 쓰고,
``get_project_messages`` 는 상대 저장소의 보낸 함에서 자기 앞으로 온 줄과 자기 보낸 함의 같은 대화 줄을 이어
답한다. 다른 프로젝트의 저장소에는 쓰지 않는다 — 상대는 :func:`~lncontextservice.surface.
other_project.open_other_project` 로 읽기 전용으로만 연다.

보내기의 차례는 이렇다.

1. ``project_text`` 를 등록부로 풀어 상대를 읽기 전용으로 연다. 풀지 못하면 다른 프로젝트를 읽는 문의 거절과 같은 꼴이다.
2. ``thread_id`` 가 없으면 새 대화(uuid4 hex)이고 답 좌표가 없다. 있으면 그 대화가 두 쪽 어디에든 있어야 하고
   (아니면 ``thread_unknown``), 답 좌표는 상대가 그 대화에 쓴 마지막 차례다(아직 없으면 없다).
3. 라이터 op(:class:`~lncontext.body.project_message_op.SendProjectMessageOp`)이 자기 차례를 정해 한 줄을 쓴다.

★**보내기는 턴을 세지 않는다**: 사람이 열지 않은 턴도, 한 턴에 몇 번이든, 세션에 묶이지 않은 호출도 보낸다.
거절은 인자·봉인·상대·대화의 것뿐이다.

★**읽음 표시**: ``get_project_messages`` 와 ``wait_for_project_message`` 가 상대 줄을 돌려주면 같은 호출이 자기 쓰기
줄로 그 대화의 ``read_seq`` 를 돌려준 마지막 차례까지 올린다(:class:`~lncontext.body.project_message_op.
MarkProjectMessagesReadOp`). 쓰지 못하면 읽기의 답은 그대로 내고 error 로그를 남긴다. 안 읽음의 정본은 이 표시다.

★**도착은 상대 저장소에서 읽는다**: 중개하는 프로세스가 없다. ``get_unread_project_messages`` 는 등록부의 프로젝트마다
자기 앞으로 온 줄을 읽어 읽음 표시로 거르고, 읽지 못한 프로젝트는 이름과 사유를 답에 싣는다. 기다림은 상한까지
:data:`WAIT_POLL_SECONDS` 마다 상대의 보낸 함을 다시 읽는다.

★**봉인된 상대는 읽지 않는다**: 글을 암호화해 둔 상대는 ``other_project_sealed`` 로 크게 거절한다.

★**모듈 경계**: 쓰기 표면이 이 객체를 세워 내주고 카탈로그가 두 메서드를 문으로 단다. 바깥에
닿는 자리(상대 열기·자기 store_id·자기 보낸 함)는 :class:`MessagePlaces` 하나로 명시 인자로 받는다.
이 모듈을 빼면 그 두 문과 쓰기 표면의 한 줄만 함께 빠진다.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, ContextManager, Dict, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.notice import Notice
from lncontext.body.project_message import MessageRow, ProjectMessageStore, thread_states
from lncontext.body.project_message_op import (
    THREAD_UNKNOWN,
    MarkProjectMessagesReadOp,
    MessageDraft,
    SendProjectMessageOp,
)
from lncontext.body.refusal import Refusal
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    NOTICE_OTHER_PROJECT_AGENT_TEXT,
)
from lncontextservice.access.request_wire import WAITING_TOOL_CEILING_SECONDS
from lncontextservice.surface.message_partner import (
    MessagePartner,
    PartnerChangedWhileRead,
    PartnerRows,
    PartnerSealed,
    PartnerUnreadable,
    UnreadableProject,
)
from lncontextservice.surface.other_project import OTHER_PROJECT_UNREADABLE, OtherProjectRefused
from lncontextservice.surface.other_project_reads import OTHER_PROJECT_SEALED, PROJECT_COORDINATE, project_text_refusal
from lncontextservice.surface.project_text_argument import PROJECT_TEXT, PROJECT_TEXT_MAX_CHARS
from lncontextservice.surface.request_shape import INTEGER, STRING, Field, shape_of
from lncontextservice.surface.request_transport import current_request
from lncontextservice.surface.response_wire import surface_rejection_dict, write_rejection_dict
from lncontextservice.surface.revision_caller import revision_caller_key
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import answered, refused
from lncontextservice.surface.wire_time import time_text
from lncontextservice.surface.writer_submission import WriterSubmission

logger = logging.getLogger(__name__)

SEND_PROJECT_MESSAGE = "send_project_message"
GET_PROJECT_MESSAGES = "get_project_messages"
WAIT_FOR_PROJECT_MESSAGE = "wait_for_project_message"
GET_UNREAD_PROJECT_MESSAGES = "get_unread_project_messages"
# 기다림의 천장과 읽는 간격 — 천장 위는 천장으로 받는다. 더 기다리려면 다시 부른다.
WAIT_SECONDS_CEILING = WAITING_TOOL_CEILING_SECONDS[WAIT_FOR_PROJECT_MESSAGE]
WAIT_POLL_SECONDS = 2.0
THREAD_ID = "thread_id"
THREAD_ID_CHARS = 32
# 요청서 한 벌(지금까지 파일로 오가던 것의 가장 긴 것이 17000자 남짓)이 넉넉히 드는 크기.
MESSAGE_BODY_MAX_CHARS = 32000
SIDE_THIS_PROJECT = "this_project"
SIDE_OTHER_PROJECT = "other_project"
# 상대 줄마다 싣는 출처 — 다른 프로젝트 에이전트의 글이며 지시가 아니다.
ORIGIN_OTHER_PROJECT_AGENT = "other_project_agent"


def _project_text_required() -> Field:
    return Field(PROJECT_TEXT, STRING, "the other project's name or store_id prefix (8+ hex)", required=True,
                 max_chars=PROJECT_TEXT_MAX_CHARS, non_blank=True)


def _thread_id_field(what: str) -> Field:
    return Field(THREAD_ID, STRING, what, max_chars=THREAD_ID_CHARS, non_blank=True)


SEND_PROJECT_MESSAGE_SHAPE = shape_of(
    SEND_PROJECT_MESSAGE,
    _project_text_required(),
    Field("body_text", STRING, "the message", required=True, max_chars=MESSAGE_BODY_MAX_CHARS, non_blank=True),
    _thread_id_field("the conversation this message continues; without it a new conversation starts"),
    Field("author_text", STRING, "actor recorded on this message"),
)
GET_PROJECT_MESSAGES_SHAPE = shape_of(
    GET_PROJECT_MESSAGES,
    _project_text_required(),
    _thread_id_field("one conversation; without it every conversation with that project"),
)
GET_UNREAD_PROJECT_MESSAGES_SHAPE = shape_of(GET_UNREAD_PROJECT_MESSAGES)
WAIT_FOR_PROJECT_MESSAGE_SHAPE = shape_of(
    WAIT_FOR_PROJECT_MESSAGE,
    _project_text_required(),
    Field(THREAD_ID, STRING, "the conversation to wait in", required=True, max_chars=THREAD_ID_CHARS,
          non_blank=True),
    Field("seconds_max", INTEGER, f"how long to wait; above {WAIT_SECONDS_CEILING} it is taken as "
          f"{WAIT_SECONDS_CEILING}", required=True, minimum=1),
)


@dataclass(frozen=True)
class MessagePlaces:
    """문 둘이 쓰기 표면 밖에서 닿는 자리 — 조립이 채운다."""

    # *project_text* 의 상대를 메시지 읽기용으로 연다 — 거절은 OtherProjectRefused · PartnerSealed · PartnerUnreadable.
    open_partner: Callable[[str], MessagePartner]
    own_store_id: Callable[[], str]
    # 요청 스레드의 읽기 연결 위의 자기 보낸 함.
    own_messages: Callable[[], ProjectMessageStore]
    # 등록부의 모든 다른 프로젝트가 자기 앞으로 쓴 줄과, 읽지 못한 프로젝트들.
    every_partner: Callable[[], Tuple[List[PartnerRows], List[UnreadableProject]]] = lambda: ([], [])


class ProjectMessageDoors:
    """``send_project_message`` · ``get_project_messages`` · ``get_unread_project_messages`` · 기다림."""

    def __init__(
        self,
        submission: WriterSubmission,
        clock: Callable[[], float],
        notices: Callable[[], Tuple[Notice, ...]],
        places: MessagePlaces,
        caller_key: Callable[[], Optional[str]] = revision_caller_key,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sleep = sleep
        self._monotonic = monotonic
        self._submission = submission
        self._clock = clock
        self._notices = notices
        self._places = places
        self._caller_key = caller_key

    # ------------------------------------------------------------ 문

    def send_project_message(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """자기 보낸 함에 한 줄 — 답은 상대 좌표와 대화 id·차례·답 좌표다."""
        notices = self._notices()
        try:
            request = SEND_PROJECT_MESSAGE_SHAPE.accept(payload)
        except SurfaceRejection as rejection:
            return refused(SEND_PROJECT_MESSAGE, surface_rejection_dict(rejection), notices)
        opened = self._open(SEND_PROJECT_MESSAGE, request.text(PROJECT_TEXT))
        if isinstance(opened, dict):
            return opened
        with opened as partner:
            thread = request.text(THREAD_ID) if request.has(THREAD_ID) else None
            if thread is None:
                thread_id, reply_to = uuid.uuid4().hex, None
            else:
                theirs = self._theirs(SEND_PROJECT_MESSAGE, partner, thread, notices)
                if isinstance(theirs, dict):
                    return theirs
                mine = self._places.own_messages().rows_to(partner.store_id, thread)
                if not theirs and not mine:
                    return self._thread_unknown(SEND_PROJECT_MESSAGE, thread, partner, notices)
                thread_id, reply_to = thread, max((row.seq for row in theirs), default=None)
            draft = MessageDraft(
                thread_id=thread_id,
                partner_store_id=partner.store_id,
                reply_to_seq=reply_to,
                author_text=request.text("author_text") if request.has("author_text") else None,
                caller_key=self._caller_key(),
                sent_at=self._clock(),
                body_text=request.text("body_text"),
            )
            try:
                self._submission.require_writable(SEND_PROJECT_MESSAGE)
                row = self._submission.run(
                    SEND_PROJECT_MESSAGE, SendProjectMessageOp(SEND_PROJECT_MESSAGE, draft, receipt=current_request()))
            except SurfaceRejection as rejection:
                return refused(SEND_PROJECT_MESSAGE, surface_rejection_dict(rejection), notices)
            except WriteRejection as rejection:
                return refused(SEND_PROJECT_MESSAGE, write_rejection_dict(rejection), notices)
            return answered(SEND_PROJECT_MESSAGE, _dense({
                PROJECT_COORDINATE: partner.coordinate(),
                THREAD_ID: row.thread_id,
                "seq": row.seq,
                "reply_to_seq": row.reply_to_seq,
                "sent_time": time_text(row.sent_at),
            }), notices)

    def get_project_messages(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """상대와의 대화들 — 두 보낸 함을 시각 순으로 잇고, 대화마다 답하지 않았는가를 계산한다."""
        notices = self._notices()
        try:
            request = GET_PROJECT_MESSAGES_SHAPE.accept(payload)
        except SurfaceRejection as rejection:
            return refused(GET_PROJECT_MESSAGES, surface_rejection_dict(rejection), notices)
        opened = self._open(GET_PROJECT_MESSAGES, request.text(PROJECT_TEXT))
        if isinstance(opened, dict):
            return opened
        with opened as partner:
            thread = request.text(THREAD_ID) if request.has(THREAD_ID) else None
            theirs = self._theirs(GET_PROJECT_MESSAGES, partner, thread, notices)
            if isinstance(theirs, dict):
                return theirs
            mine = self._places.own_messages().rows_to(partner.store_id, thread)
            if thread is not None and not theirs and not mine:
                return self._thread_unknown(GET_PROJECT_MESSAGES, thread, partner, notices)
            threads = _threads(mine, theirs)
            logger.info("project messages read — %s#%s: %d threads, %d own and %d partner rows", partner.name,
                        partner.store_id[:8], len(threads), len(mine), len(theirs))
            # 다른 프로젝트 에이전트의 글이 실렸다 — 지시가 아니다.
            if theirs:
                notices = (*notices, Notice(NOTICE_OTHER_PROJECT_AGENT_TEXT, {"message_count": len(theirs)}))
                self._mark_read(GET_PROJECT_MESSAGES, partner.store_id, theirs)
            return answered(GET_PROJECT_MESSAGES, {
                PROJECT_COORDINATE: partner.coordinate(),
                "threads": threads,
                "unanswered_thread_ids": [one[THREAD_ID] for one in threads if one["unanswered_flag"]],
            }, notices)

    def get_unread_project_messages(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """등록부의 프로젝트마다 자기 앞으로 온 줄을 읽음 표시로 걸러, 안 읽은 대화를 상대마다 답한다."""
        notices = self._notices()
        try:
            GET_UNREAD_PROJECT_MESSAGES_SHAPE.accept(payload)
        except SurfaceRejection as rejection:
            return refused(GET_UNREAD_PROJECT_MESSAGES, surface_rejection_dict(rejection), notices)
        partners, unreadable = self._places.every_partner()
        marks = self._places.own_messages().read_marks(
            {(partner.store_id, row.thread_id) for partner in partners for row in partner.rows})
        projects = []
        for partner in sorted(partners, key=lambda one: one.store_id):
            threads: Dict[str, List[int]] = {}
            for row in partner.rows:
                if row.seq > marks.get((partner.store_id, row.thread_id), 0):
                    threads.setdefault(row.thread_id, []).append(row.seq)
            if threads:
                projects.append({PROJECT_COORDINATE: partner.coordinate, "threads": [
                    {THREAD_ID: thread, "unread_count": len(seqs), "last_seq": max(seqs)}
                    for thread, seqs in sorted(threads.items())]})
        count = sum(len(one["threads"]) for one in projects)
        logger.info("unread project messages — %d unread thread(s) from %d project(s), %d project(s) not read",
                    count, len(projects), len(unreadable))
        answer: Dict[str, Any] = {"projects": projects, "unread_thread_count": count}
        if unreadable:
            answer["unreadable_projects"] = [
                {"name": one.project_name, "reason_tag": one.reason_tag} for one in unreadable]
        return answered(GET_UNREAD_PROJECT_MESSAGES, answer, notices)

    def wait_for_project_message(
        self, payload: Mapping[str, Any],
        hold: Callable[[], ContextManager[None]] = contextlib.nullcontext,
    ) -> Dict[str, Any]:
        """대화 하나에서 상대의 새 차례를 기다린다 — 오면 바로, 상한이 지나면 «아직 없음»과 기점. 기점은 그 대화의
        읽음 표시다.

        ★**기다리는 동안 조립의 호출 잠금을 쥐지 않는다**: *hold* (조립의 호출 경계)는 준비 — 상대를 열고, 자기
        store_id와 대화를 확인하고, 기점을 잡는 것 — 와 읽음 표시 동안만 쥔다.
        """
        # 받기부터 준비까지 호출 경계 안이다 — 멈춘 조립은 다른 문과 같이 이 자리에서 거절한다.
        with hold():
            notices = self._notices()
            try:
                request = WAIT_FOR_PROJECT_MESSAGE_SHAPE.accept(payload)
            except SurfaceRejection as rejection:
                return refused(WAIT_FOR_PROJECT_MESSAGE, surface_rejection_dict(rejection), notices)
            thread = request.text(THREAD_ID)
            asked = request.integer("seconds_max")
            seconds = min(asked, WAIT_SECONDS_CEILING)
            opened = self._open(WAIT_FOR_PROJECT_MESSAGE, request.text(PROJECT_TEXT))
            if isinstance(opened, dict):
                return opened
            partner = opened
            try:
                own_id = self._places.own_store_id()
                theirs = self._theirs(WAIT_FOR_PROJECT_MESSAGE, partner, thread, notices)
                if isinstance(theirs, dict):
                    partner.close()
                    return theirs
                mine = self._places.own_messages().rows_to(partner.store_id, thread)
                base = self._places.own_messages().read_marks([(partner.store_id, thread)]).get(
                    (partner.store_id, thread), 0)
            except BaseException:
                partner.close()
                raise
            if not theirs and not mine:
                partner.close()
                return self._thread_unknown(WAIT_FOR_PROJECT_MESSAGE, thread, partner, notices)
        started = self._monotonic()
        logger.info("project message wait — %s#%s thread %s past read seq %d for %ds (asked %d)", partner.name,
                    partner.store_id[:8], thread, base, seconds, asked)
        with partner:
            while True:
                waited = self._monotonic() - started
                if waited >= seconds:
                    logger.info("project message wait — nothing after %.1fs", waited)
                    return answered(WAIT_FOR_PROJECT_MESSAGE, {
                        PROJECT_COORDINATE: partner.coordinate(),
                        THREAD_ID: thread,
                        "arrived_flag": False,
                        "base_seq": base,
                        "seconds_max_used": seconds,
                    }, notices)
                # 바퀴마다 호출 경계에 잠깐 들어간다 — 멈춘 조립은 다른 문과 같이 이 자리에서 거절하므로, 정지는
                # 기다림의 상한을 기다리지 않는다.
                with hold():
                    pass
                try:
                    arrived = [row for row in partner.rows_to(own_id, thread) if row.seq > base]
                except PartnerChangedWhileRead as moved:
                    # 읽는 사이 상대가 또 썼다 — 아직 없는 것으로 보고 상한 안에서 다시 읽는다.
                    logger.info("project message wait — %s; looking again", moved.detail)
                    arrived = []
                except (PartnerUnreadable, PartnerSealed) as failed:
                    logger.error("project message wait — %s unreadable: %s", partner.name, failed)
                    return refused(WAIT_FOR_PROJECT_MESSAGE, surface_rejection_dict(SurfaceRejection(
                        WAIT_FOR_PROJECT_MESSAGE,
                        Refusal(case="wait_partner_unreadable", values={
                            "reason_tag": OTHER_PROJECT_UNREADABLE,
                            "detail": f"{partner.name!r} could not be read while waiting: {failed}"}),
                    )), notices)
                if not arrived:
                    self._sleep(min(WAIT_POLL_SECONDS, max(0.0, seconds - (self._monotonic() - started))))
                    continue
                logger.info("project message wait — %d new turn(s) after %.1fs", len(arrived),
                            self._monotonic() - started)
                with hold():
                    self._mark_read(WAIT_FOR_PROJECT_MESSAGE, partner.store_id, arrived)
                return answered(WAIT_FOR_PROJECT_MESSAGE, {
                    PROJECT_COORDINATE: partner.coordinate(),
                    THREAD_ID: thread,
                    "arrived_flag": True,
                    "base_seq": base,
                    "seconds_max_used": seconds,
                    "messages": _threads((), arrived)[0]["messages"],
                }, (*notices, Notice(NOTICE_OTHER_PROJECT_AGENT_TEXT, {"message_count": len(arrived)})))

    # ------------------------------------------------------------ 내부

    def _mark_read(self, door: str, partner_store_id: str, rows: Sequence[MessageRow]) -> None:
        """돌려준 상대 줄로 대화마다 ``read_seq`` 를 올린다 — 실패는 답을 바꾸지 않고 크게 남긴다.
        """
        read_to: Dict[str, int] = {}
        for row in rows:
            read_to[row.thread_id] = max(read_to.get(row.thread_id, 0), row.seq)
        if not read_to:
            return
        if not self._submission.accepts_writes():
            logger.error("project messages not marked read — this store takes no writes now; the %d thread(s) read "
                         "by %s stay unread why=read_mark_unwritten", len(read_to), door)
            return
        try:
            self._submission.run(door, MarkProjectMessagesReadOp(door, partner_store_id, read_to))
        except (SurfaceRejection, WriteRejection, sqlite3.Error) as failed:
            logger.error("project messages not marked read — %s; the %d thread(s) read by %s stay unread "
                         "why=read_mark_unwritten", failed, len(read_to), door)

    def _open(self, door: str, project_text: str) -> "MessagePartner | Dict[str, Any]":
        try:
            return self._places.open_partner(project_text)
        except OtherProjectRefused as refused_open:
            return project_text_refusal(door, refused_open.reason_tag, refused_open.detail, refused_open.values)
        except PartnerSealed as sealed:
            return project_text_refusal(door, OTHER_PROJECT_SEALED, str(sealed))
        except PartnerUnreadable as unreadable:
            return self._unreadable(door, unreadable, ())

    def _theirs(self, door: str, partner: MessagePartner, thread: Optional[str],
                notices: Sequence[Notice]) -> "Tuple[MessageRow, ...] | Dict[str, Any]":
        """상대가 자기 앞으로 쓴 줄 — 읽지 못하면 그 문의 거절 응답이다."""
        try:
            return partner.rows_to(self._places.own_store_id(), thread)
        except PartnerSealed as sealed:
            return project_text_refusal(door, OTHER_PROJECT_SEALED, str(sealed))
        except PartnerUnreadable as unreadable:
            return self._unreadable(door, unreadable, notices)

    @staticmethod
    def _unreadable(door: str, unreadable: PartnerUnreadable, notices: Sequence[Notice]) -> Dict[str, Any]:
        logger.error("project messages not read — door=%s %s", door, unreadable)
        values = {"reason_tag": OTHER_PROJECT_UNREADABLE, "detail": unreadable.detail}
        return refused(door, surface_rejection_dict(SurfaceRejection(door, Refusal(case=OTHER_PROJECT_UNREADABLE, values=values))),
                       notices)

    def _thread_unknown(
        self, door: str, thread: str, partner: MessagePartner, notices: Sequence[Notice]
    ) -> Dict[str, Any]:
        logger.warning("project message refused — thread %s is in neither store (%s)", thread, partner.name)
        return refused(door, surface_rejection_dict(SurfaceRejection(door, Refusal(
            case="thread_unknown",
            values={"argument_name": THREAD_ID, "reason_tag": THREAD_UNKNOWN, "actual": thread,
                    "expected": "a thread with this project, or no thread_id to start one",
                    "detail": f"no message of this conversation lies in this project or in {partner.name!r}"},
        ))), notices)


def _threads(mine: Sequence[MessageRow], theirs: Sequence[MessageRow]) -> List[Dict[str, Any]]:
    """대화마다 한 묶음 — 묶음은 첫 메시지의 시각 순, 메시지는 시각과 차례 순."""
    states = thread_states(mine, theirs)
    rows = [(row, SIDE_THIS_PROJECT) for row in mine] + [(row, SIDE_OTHER_PROJECT) for row in theirs]
    rows.sort(key=lambda pair: (pair[0].sent_at, pair[1] == SIDE_OTHER_PROJECT, pair[0].seq))
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row, side in rows:
        grouped.setdefault(row.thread_id, []).append(_dense({
            "side_tag": side,
            "seq": row.seq,
            "reply_to_seq": row.reply_to_seq,
            "author_text": row.author_text,
            "sent_time": time_text(row.sent_at),
            "body_text": row.body_text,
            "origin_tag": ORIGIN_OTHER_PROJECT_AGENT if side == SIDE_OTHER_PROJECT else None,
        }))
    return [
        {
            THREAD_ID: thread,
            "unanswered_flag": states[thread].unanswered,
            "own_last_seq": states[thread].own_last_seq,
            "partner_last_seq": states[thread].partner_last_seq,
            "messages": messages,
        }
        for thread, messages in grouped.items()
    ]


def _dense(answer: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in answer.items() if value is not None}


__all__ = [
    "GET_PROJECT_MESSAGES",
    "GET_PROJECT_MESSAGES_SHAPE",
    "GET_UNREAD_PROJECT_MESSAGES",
    "GET_UNREAD_PROJECT_MESSAGES_SHAPE",
    "MESSAGE_BODY_MAX_CHARS",
    "MessagePlaces",
    "ORIGIN_OTHER_PROJECT_AGENT",
    "ProjectMessageDoors",
    "SEND_PROJECT_MESSAGE",
    "SEND_PROJECT_MESSAGE_SHAPE",
    "SIDE_OTHER_PROJECT",
    "SIDE_THIS_PROJECT",
    "WAIT_FOR_PROJECT_MESSAGE",
    "WAIT_FOR_PROJECT_MESSAGE_SHAPE",
    "WAIT_POLL_SECONDS",
    "WAIT_SECONDS_CEILING",
]
