"""managed_embedding_runtime — 배선이 설치 디렉터리를 말할 때만 ollama 를 띄우는 선택 기능.

기본은 **꺼져 있다**. 임베딩 서버는 사용자가 ollama.com 이 안내하는 대로
직접 띄우는 전제가 그대로이고, 이 모듈은 배선의 선택 env 하나가 설치된 런타임
디렉터리를 가리킬 때만 조립에 끼워진다. 이미 그 꼴로 쓰는 무대가
있어 없애지 않고 옵션으로 들였다.

하는 일은 셋이다. 접속처의 ``/api/tags`` 를 읽어 «서버가 답하나 · 모델이 있나»를
가르는 상태 조회, 디렉터리의 실행 파일을 CPU 전용 환경으로 **분리 기동**하고 로그와
PID 를 그 디렉터리에 남기는 기동기, 그리고 닿지 못한 첫 실패에서만 sidecar 잠금
아래 상태를 재확인해 필요할 때만 띄우고 준비를 기다린 뒤 같은 요청을 한 번 다시
보내는 회복 수송.

★**하지 않는 것**: 모델을 내려받지 않는다(서버는 사는데 모델이 없으면 종전 처방
문면으로 멈춘다) · 도구 인자로 받은 임의 명령을 실행하지 않는다(실행 파일은 그
디렉터리의 ``ollama`` 하나다) · 띄운 프로세스를 ln-context 가 끄지 않는다(분리
기동이라 이 프로세스보다 오래 산다 — 끄는 것은 사람의 몫이고 PID 파일이 그 자리를
말한다).

★**자식 환경 사본**: 기동기는 ``dict(os.environ)`` 에 CPU 전용·주소·모델 자리 변수를
얹어 자식에 물려준다 — 이 프로세스의 동작을 env 로 가르는 읽기가 아니라 남의
프로세스에 환경을 넘기는 일이라, 환경 읽기 게이트(``tests/test_environment_reads``)
에 그 축의 이름으로 선다.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Dict, List, Optional
from urllib.parse import urlsplit

from lnportableio.loopback_endpoint import open_url_bypassing_proxy_if_loopback

from lnportableio.file_lock import exclusive_file_lock
from lncontext.search.region_embedder import (
    EmbeddingError,
    EmbeddingUnreachableError,
    EmbedTransport,
)
from lnportableio.text_file import write_text

logger = logging.getLogger(__name__)

# 상태 조회의 시한 — 살아 있는 서버는 밀리초에 답한다. 길게 두면 «닿지 못함»의
# 판정 자체가 그만큼 늦어져 회복이 늦게 시작된다.
STATUS_TIMEOUT_SECONDS = 1.0
# 기동 뒤 준비를 기다리는 시한과 폴링 간격 — 외부 판의 실측값 그대로다.
STARTUP_TIMEOUT_SECONDS = 15.0
STARTUP_POLL_SECONDS = 0.1
# 기동 경합의 잠금 대기 — 두 프로세스가 같은 디렉터리를 동시에 띄우려 할 때 뒤의
# 것이 앞의 준비를 기다리는 시간이다.
LAUNCH_LOCK_SECONDS = 20.0

# 디렉터리 안의 관례 이름 — 정본은 여기 한 자리다.
EXECUTABLE_NAME = "ollama.exe" if sys.platform == "win32" else "ollama"
MODELS_DIRECTORY_NAME = "models"
LOG_FILE_NAME = "server.log"
PID_FILE_NAME = "server.pid"
LOCK_FILE_NAME = "server.lock"

# 자식에 얹는 환경 — CPU 전용(GPU 백엔드 셋 전부 끔) · 모델 하나 · 병렬 하나.
CPU_ONLY_ENVIRONMENT: Dict[str, str] = {
    "CUDA_VISIBLE_DEVICES": "-1",
    "GGML_VK_VISIBLE_DEVICES": "-1",
    "OLLAMA_VULKAN": "0",
    "OLLAMA_MAX_LOADED_MODELS": "1",
    "OLLAMA_NUM_PARALLEL": "1",
}


class EmbeddingRuntimeError(EmbeddingError):
    """회복이 실패했다 — 문면이 원인(모델 부재·기동 실패·시한)과 로그 자리를 싣는다."""


@dataclass(frozen=True)
class EmbeddingRuntimeStatus:
    """접속처 한 번 조회의 결과 — 세 사실은 서로 다른 병이라 따로 든다."""

    host: str
    model: str
    server_available_flag: bool
    model_available_flag: bool
    detail_text: str = ""

    @property
    def ready_flag(self) -> bool:
        return self.server_available_flag and self.model_available_flag

    def line(self) -> str:
        return (
            f"managed embedding runtime — host {self.host} · model {self.model!r} "
            f"· server {'up' if self.server_available_flag else 'down'} · model "
            f"{'present' if self.model_available_flag else 'absent'}"
            + (f" · {self.detail_text}" if self.detail_text else "")
        )


def read_runtime_status(host: str, model: str) -> EmbeddingRuntimeStatus:
    """``/api/tags`` 하나로 두 사실을 읽는다.

    «닿지 못함»(연결 거부·이름 해소·시간 초과)만 서버 부재다. HTTP 오류 응답과
    깨진 JSON 은 **누군가 그 포트에서 답한 것**이라 서버 있음·모델 없음으로
    분류하고 사유를 싣는다 — 부재로 읽으면 회복이 그 옆에 둘째 서버를 띄운다.


    요청은 :func:`~lnportableio.loopback_endpoint.open_url_bypassing_proxy_if_loopback`
    으로 연다 — loopback 접속처는 환경의 ``http_proxy`` 를 지나지 않아, 프록시의
    답을 이 기계의 ollama 답으로 읽지 않는다.
    """
    base = host.rstrip("/")
    try:
        response = open_url_bypassing_proxy_if_loopback(
            base + "/api/tags", timeout=STATUS_TIMEOUT_SECONDS
        )
    except urllib.error.HTTPError as answered:
        return EmbeddingRuntimeStatus(
            base, model, True, False,
            f"the server answered HTTP {answered.code} to /api/tags",
        )
    except http.client.HTTPException as garbled:
        # 그 포트의 무언가가 HTTP 가 아닌 것을 답했다(BadStatusLine 류) — 부재로
        # 읽으면 그 옆에 둘째 서버를 띄운다. 답한 것은 답한 것이다.
        return EmbeddingRuntimeStatus(
            base, model, True, False,
            f"something answered at /api/tags but not as HTTP ({garbled})",
        )
    except (OSError, ValueError) as unreachable:
        return EmbeddingRuntimeStatus(base, model, False, False, str(unreachable))
    # 여기부터는 헤더를 받은 뒤다 — 본문이 늦거나 끊겨도 «누군가 답했다»는 사실은
    # 남으므로 서버 없음으로 접지 않는다. IncompleteRead 는
    # OSError 가 아니라 HTTPException 이다(3차).
    try:
        with response:
            raw = response.read()
    except (OSError, ValueError, http.client.HTTPException) as truncated:
        return EmbeddingRuntimeStatus(
            base, model, True, False,
            f"the server answered /api/tags but its body could not be read ({truncated})",
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError as malformed:
        return EmbeddingRuntimeStatus(
            base, model, True, False,
            f"the server answered /api/tags with unreadable JSON ({malformed})",
        )
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return EmbeddingRuntimeStatus(
            base, model, True, False, "the server answered without a model list"
        )
    present = any(
        isinstance(entry, dict) and entry.get("name", entry.get("model")) == model
        for entry in models
    )
    detail = "" if present else "the configured model is not installed; no automatic download"
    return EmbeddingRuntimeStatus(base, model, True, present, detail)


class OllamaLauncher:
    """설치된 디렉터리의 ``ollama serve`` 를 분리 기동한다 — 어느 플랫폼에서든 같은 코드."""

    def __init__(self, directory: str, host: str) -> None:
        address = urlsplit(host)
        if (
            address.scheme != "http"
            or address.hostname not in ("127.0.0.1", "localhost")
            or address.username or address.password
            or address.path not in ("", "/")
            or address.query or address.fragment
            or not address.port
        ):
            raise ValueError(
                "a managed embedding runtime requires an explicit loopback "
                f"http://127.0.0.1:<port> endpoint — got {host!r}. A remote or "
                "unmanaged server is never started by ln-context."
            )
        root = Path(directory)
        if not root.is_absolute():
            raise ValueError(
                "the managed embedding runtime directory has to be an absolute "
                f"path — got {directory!r}"
            )
        self.root = root
        self.address = f"127.0.0.1:{address.port}"

    # ------------------------------------------------------------ 조회

    def executable(self) -> Path:
        return self.root / EXECUTABLE_NAME

    def log_path(self) -> Path:
        return self.root / LOG_FILE_NAME

    def lock_path(self) -> Path:
        return self.root / LOCK_FILE_NAME

    # ------------------------------------------------------------ 기동

    def start(self) -> "subprocess.Popen[bytes]":
        """실행 파일과 models 가 있어야 띄운다 — 없으면 무엇이 없는지 실어 멈춘다."""
        executable = self.executable()
        models = self.root / MODELS_DIRECTORY_NAME
        if not executable.is_file() or not models.is_dir():
            raise FileNotFoundError(
                f"the managed embedding runtime is not installed at {self.root} — "
                f"expected {executable.name} and a {MODELS_DIRECTORY_NAME}/ directory "
                "there (ln-context never downloads them)"
            )
        environment = dict(os.environ)
        environment.update(CPU_ONLY_ENVIRONMENT)
        environment["OLLAMA_HOST"] = self.address
        environment["OLLAMA_MODELS"] = str(models)
        log: IO[bytes] = self.log_path().open("ab")
        try:
            process = subprocess.Popen(
                [str(executable), "serve"],
                cwd=str(self.root), env=environment,
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                **self._detach_arguments(),
            )
        finally:
            log.close()  # 자식은 제 기술자 사본을 들고 간다
        logger.info(
            "managed embedding runtime started — pid %d · %s serve · log %s",
            process.pid, executable, self.log_path(),
        )
        try:
            write_text(self.root / PID_FILE_NAME, str(process.pid))
        except OSError as unwritable:
            # 프로세스는 이미 살아 있다 — PID 를 못 적은 것은 «끌 자리를 모른다»는
            # 사실이라 죽이지 않고 크게 알린다.
            logger.error(
                "managed embedding runtime is running (pid %d) but its pid file "
                "could not be written — %s (%s)",
                process.pid, self.root / PID_FILE_NAME, unwritable,
            )
        return process

    @staticmethod
    def _detach_arguments() -> Dict[str, Any]:
        if sys.platform == "win32":  # pragma: no cover — POSIX 게이트에서는 안 돈다
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            return {
                "startupinfo": startup,
                "creationflags": (
                    subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                ),
            }
        return {"start_new_session": True}


class ManagedEmbeddingRuntime:
    """상태 조회 + 기동기 = 회복. 준비돼 있으면 아무것도 띄우지 않는다."""

    def __init__(
        self,
        host: str,
        model: str,
        launcher: OllamaLauncher,
        startup_timeout: float = STARTUP_TIMEOUT_SECONDS,
    ) -> None:
        self._host = host
        self._model = model
        self._launcher = launcher
        self._startup_timeout = startup_timeout

    def status(self) -> EmbeddingRuntimeStatus:
        status = read_runtime_status(self._host, self._model)
        logger.debug("%s", status.line())
        return status

    def recover(self) -> EmbeddingRuntimeStatus:
        """준비될 때까지 — 잠금 아래 재확인, 필요할 때만 기동, 준비 폴링.

        회복 경계 안의 어떤 실패도 :class:`EmbeddingRuntimeError` 로 나간다 —
        잠금 파일을 못 만들거나 잠금 대기가 시한을 넘긴 OSError·TimeoutError 도
        같은 형으로 번역해, 부르는 쪽이 원래의 «닿지 못함» 문면과 함께 실을 수
        있게 한다.
        """
        status = self.status()
        if status.ready_flag:
            return status
        try:
            return self._recover_under_lock()
        except EmbeddingRuntimeError:
            raise
        except (OSError, TimeoutError) as failed:
            raise EmbeddingRuntimeError(
                "the managed embedding runtime could not take its launch lock "
                f"({self._launcher.lock_path()}) — {failed}"
            ) from failed

    def _recover_under_lock(self) -> EmbeddingRuntimeStatus:
        with exclusive_file_lock(self._launcher.lock_path(), timeout=LAUNCH_LOCK_SECONDS):
            status = self.status()  # 앞선 경합자가 이미 띄웠을 수 있다
            if status.ready_flag:
                return status
            if status.server_available_flag:
                raise EmbeddingRuntimeError(
                    f"the embedding server at {status.host} is up but "
                    f"{status.detail_text} — install the model there; "
                    "ln-context does not start a second server"
                )
            try:
                process = self._launcher.start()
            except OSError as failed:
                raise EmbeddingRuntimeError(
                    f"the managed embedding runtime could not be started — {failed}"
                ) from failed
            deadline = time.monotonic() + self._startup_timeout
            while time.monotonic() < deadline:
                status = self.status()
                if status.ready_flag:
                    logger.info("managed embedding runtime ready — %s", status.host)
                    return status
                if status.server_available_flag:
                    raise EmbeddingRuntimeError(
                        f"the managed embedding server came up at {status.host} but "
                        f"{status.detail_text}"
                    )
                if process.poll() is not None:
                    raise EmbeddingRuntimeError(
                        "the managed embedding runtime exited before it was ready "
                        f"(exit {process.returncode}) — read {self._launcher.log_path()}"
                    )
                time.sleep(STARTUP_POLL_SECONDS)
            raise EmbeddingRuntimeError(
                f"the managed embedding runtime did not become ready within "
                f"{self._startup_timeout}s — read {self._launcher.log_path()}"
            )


def recovering_embed_transport(
    transport: EmbedTransport, runtime: ManagedEmbeddingRuntime
) -> EmbedTransport:
    """닿지 못한 첫 실패에서만 회복하고 같은 요청을 **한 번** 다시 보내는 수송.

    모델 부재와 인증 거절(:class:`~lncontext.search.region_embedder.EmbeddingAuthError`)은 서버가 답한 것이라 회복
    대상이 아니고 그대로 올라간다. 회복이 실패하면 원래 문면과
    회복 실패 문면을 함께 실어 올린다 — 둘 중 하나만 남기면 «왜 안 붙나»의 절반이
    가라앉는다.
    """

    def recovering(model: str, texts: List[str]) -> List[List[float]]:
        try:
            return transport(model, texts)
        except EmbeddingUnreachableError as unreachable:
            logger.warning(
                "embedding server unreachable — trying the managed runtime once "
                "(%s)", unreachable,
            )
            try:
                runtime.recover()
            except EmbeddingRuntimeError as recovery_failed:
                raise EmbeddingError(
                    f"{unreachable}\nThe managed embedding runtime could not "
                    f"recover it either: {recovery_failed}"
                ) from recovery_failed
            return transport(model, texts)

    return recovering


def managed_runtime(
    host: str, model: str, directory: Optional[str]
) -> Optional[ManagedEmbeddingRuntime]:
    """seam 이 부르는 한 함수 — 디렉터리가 없으면 ``None``, 있으면 검증된 런타임."""
    if directory is None:
        return None
    return ManagedEmbeddingRuntime(host, model, OllamaLauncher(directory, host))
