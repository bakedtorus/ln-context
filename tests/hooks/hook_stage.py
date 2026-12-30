"""훅 시험의 무대 — 임시 디렉토리에 **실 저장소 하나**를 세운다.

훅 셋이 보는 것은 «파일시스템 위의 프로젝트»다: ``<프로젝트>/.ln_context/
store.sqlite3`` 와 그 옆의 운용 파일들. 그래서 무대도 그 자리를 실제로 만든다 —
경로 규약(발견·«옆에 선다»)이 계약의 절반이라, 메모리 저장소로는 그 절반이 아예
안 서기 때문이다.

★**네트워크도 모델도 0**: 여기서 세우는 것은 저장소와 파일뿐이고, 훅은 임베더를
안 문다(:mod:`~lncontextservice.hooks.warm_supply`). 시험이 실 ollama를 기다리는 자리가
하나도 없어야 이 층이 CI에서 완주한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from write_stage import WriteStage

from lncontext.body.process_definition import ProcessDefinition
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.surface.delivered_bodies import DeliveredBodies
from lncontextservice.surface.session_epochs import SessionEpochSource
from lncontextservice.surface.session_state import SessionKey, SessionStateFile
from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
)


class HookStage:
    """임시 프로젝트 하나 — 저장소·관측 파일·일지가 실제 자리에 선다."""

    def __init__(
        self,
        root: Path,
        process_definition: Optional[ProcessDefinition] = None,
    ) -> None:
        self.root = root
        self.store_dir = root / STORE_DIRECTORY_NAME
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.database_path = str(self.store_dir / STORE_FILE_NAME)
        self.write = WriteStage(self.database_path, process_definition)

    def close(self) -> None:
        """열린 연결을 반납한다 — 라이터 스레드는 안 뜬다(op 직접 호출)."""
        self.write.ctx.rollback()

    def plant(self, gist: str, stage_tag: str, parent: Optional[int] = None) -> int:
        """항목 하나를 세우고 **커밋한다** — 훅은 다른 연결로 읽기 때문이다.

        커밋을 안 하면 무대의 연결에만 보이는 트리가 되어, 훅이 «열린 잎 0건»을
        답하는 것이 옳은 답이 된다. 그 답으로 통과하는 시험은 아무것도 안 본다.
        """
        planted = self.write.plant(gist, stage_tag, parent)
        self.write.ctx.commit()
        return planted

    # ------------------------------------------------------------------ 세션

    def session_state(self) -> SessionStateFile:
        """저장소 옆 세션 운용 파일 — 훅이 epoch 를 적고 장부가 읽는 자리."""
        state = SessionStateFile.beside(self.database_path)
        assert state is not None
        return state

    def bound_ledger(
        self, namespace: str, session_id: str, context_id: str = "ctx-1"
    ) -> DeliveredBodies:
        """호스트 세션에 결속된 연결 문맥 하나의 장부 — 서버가 세우는 것과 같은 꼴.

        결속은 실 배선에서 PostToolUse 훅이 도구 응답을 읽어 세우지만, 훅 하나만
        보는 시험은 그 앞 단계를 여기서 대신 선다.
        """
        outcome = self.session_state().bind(SessionKey(namespace, session_id), context_id)
        assert outcome.kind in {"bound", "idempotent"}, outcome
        ledger = DeliveredBodies(SessionEpochSource(self.session_state(), context_id))
        ledger.refreshed()  # 결속 자체가 경계다 — 그 토큰을 여기서 소비해 두고 시작한다
        return ledger

    # ------------------------------------------------------------------ 재료

    def payload(self, **fields: Any) -> str:
        """훅 payload 한 벌을 stdin 원문으로 — ``cwd`` 는 이 프로젝트다."""
        document: Dict[str, Any] = {"cwd": str(self.root)}
        document.update(fields)
        return json.dumps(document, ensure_ascii=False)

    def observed_lines(self) -> list[str]:
        """관측 파일에 적힌 줄 전량(빈 줄 제외)."""
        path = self.store_dir / "observed_paths.jsonl"
        if not path.exists():
            return []
        return [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def journal_text(self) -> str:
        """일지 전문(슬롯 블록의 줄을 오래된 블록부터, 헤더 제외) — 없으면 빈 문자열."""
        log = HookJournal.beside(str(self.store_dir / "store.sqlite3"), "stage").log()
        assert log is not None
        lines = log.lines()
        return "\n".join(lines) + "\n" if lines else ""
