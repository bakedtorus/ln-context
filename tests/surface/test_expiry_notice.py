"""만료의 **셋째 loud 표면** — 다음 표면 호출에 고지가 동반된다.

만료 순간 행위자는 그 자리에 없다. error 로그와 사건은 스윕이 지고, 남은 하나가
이 시험의 과녁이다: *다음에 어느 문으로 들어오든* 그 사실이 응답에 실리는가.
"""

from __future__ import annotations

from pathlib import Path

from surface_stage import (
    SurfaceStage,
    notices_of,
    one_notice,
    stage_settings,
)

from lncontext.interface_text import (
    DRAFT_STATE_EXPIRED,
    NOTICE_DRAFTS_EXPIRED,
    REFUSAL_START_OVER,
    ROOT_NODE_NO,
)

_SHORT_WINDOW = 5.0

# 만료만 재는 초안은 뿌리 아래 idea 다 — concept 의 초안은 그 전용 문으로만 열린다.
_PLAIN = "idea"


def _short_lived(tmp_path: Path) -> SurfaceStage:
    return SurfaceStage(
        str(tmp_path / "vault.sqlite3"),
        settings=stage_settings(expiry_window=_SHORT_WINDOW),
    )


def test_expired_reservation_is_announced_on_the_next_surface_call(
    tmp_path: Path,
) -> None:
    """어느 문으로 들어오든 실린다 — 여기서는 **읽기** 문으로 들어간다."""
    stage = _short_lived(tmp_path)
    try:
        opened = stage.draft("방치될 예약", _PLAIN)
        number = opened["result"]["draft_no"]
        # 고지가 없으면 칸 자체가 없다.
        assert "notices" not in opened

        stage.advance(_SHORT_WINDOW * 10)

        announced = stage.read.retrieve_nodes({"query_text": "아무거나"})
        assert announced["ok"], announced
        # 만료는 **번호의 목록 한 건**으로 실린다 — 문면이 아니라
        # 값이라 받는 쪽이 번호를 파싱하지 않는다.
        expired = one_notice(announced, NOTICE_DRAFTS_EXPIRED)
        assert expired["expired_draft_nos"] == [number]

        # **마지막 고지 이후분**만 실린다 — 같은 만료가 두 번 나가지 않는다.
        again = stage.read.retrieve_nodes({"query_text": "아무거나"})
        assert not notices_of(again, NOTICE_DRAFTS_EXPIRED)

        # 번호는 재사용되지 않는다 — 옛 고지 문장이 말하던 그 사실을 이제
        # **동작으로** 잰다: 다음 예약은 죽은 번호를 다시 쓰지 않는다.
        reopened = stage.draft("만료 뒤의 예약", _PLAIN)
        assert reopened["ok"], reopened
        assert reopened["result"]["draft_no"] > number

        # 만료된 예약으로는 등록할 수 없다 — 새로 열어야 한다.
        refused = stage.write.modify_and_commit_draft(
            {
                "draft_no": number,
                "summary_text": "방치될 예약",
                "body_text": "방치될 예약의 본문",
                "stage_name": _PLAIN,
                "parent_no": ROOT_NODE_NO,
            }
        )
        assert not refused["ok"], refused
        fault = refused["rejection"]["faults"][0]
        assert fault["code"] == REFUSAL_START_OVER
        assert fault["draft_state"] == DRAFT_STATE_EXPIRED
    finally:
        stage.close()


def test_expiry_notice_rides_on_refusals_too(tmp_path: Path) -> None:
    """거절 응답에서 고지를 빼면 «거절만 반복하는 동안 예약이 조용히 죽는» 창이 연다."""
    stage = _short_lived(tmp_path)
    try:
        opened = stage.draft("또 방치될 예약", _PLAIN)
        number = opened["result"]["draft_no"]
        stage.advance(_SHORT_WINDOW * 10)

        refused = stage.write.create_draft({"summary_text": "요지"})  # 필수 결손
        assert not refused["ok"], refused
        expired = one_notice(refused, NOTICE_DRAFTS_EXPIRED)
        assert expired["expired_draft_nos"] == [number]
    finally:
        stage.close()


def test_a_live_reservation_is_not_swept(tmp_path: Path) -> None:
    """창 안의 예약은 건드리지 않는다 — 만료는 창 초과분만이다."""
    stage = _short_lived(tmp_path)
    try:
        opened = stage.draft("살아 있는 예약", _PLAIN)
        registered = stage.write.modify_and_commit_draft(
            {
                "draft_no": opened["result"]["draft_no"],
                "summary_text": "살아 있는 예약",
                "body_text": "살아 있는 예약의 본문",
                "stage_name": _PLAIN,
                "parent_no": ROOT_NODE_NO,
            }
        )
        assert registered["ok"], registered
        assert "notices" not in registered
    finally:
        stage.close()
