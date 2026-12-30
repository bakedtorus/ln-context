"""관리형 임베딩 런타임 — 꺼짐이 기본, 켜면 닿지 못한 첫 실패에서만 띄우고 한 번 재시도.

과녁: 1) 상태 조회가 서버·모델 두 사실을 가른다 2) 기동기는 루프백 http 포트와
절대경로만 받는다 3) 가짜 ollama 로 회복 왕복 — 닿지 못함 → 기동(CPU 전용 env ·
log · pid) → 준비 → 같은 요청 재시도 4) 서버는 사는데 모델이 없으면 띄우지 않고
멈춘다 5) 모델 부재 오류는 회복 대상이 아니다 6) 일찍 죽는 프로세스는 로그 자리를
실어 멈춘다 7) env 가 없으면 None, 비면 loud.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import socket
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Iterator, List

import pytest

from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS
from lncontext.search import managed_embedding_runtime as runtime_module
from lncontext.search.managed_embedding_runtime import (
    CPU_ONLY_ENVIRONMENT,
    EXECUTABLE_NAME,
    LOG_FILE_NAME,
    PID_FILE_NAME,
    EmbeddingRuntimeError,
    ManagedEmbeddingRuntime,
    OllamaLauncher,
    managed_runtime,
    read_runtime_status,
    recovering_embed_transport,
)
from lncontext.search.region_embedder import (
    EmbeddingError,
    EmbeddingUnreachableError,
    ollama_embed_transport,
)
from lncontextservice.access.profile_home import ProfileHome
from lncontextservice.search_settings import managed_ollama_directory_if_set
from lnsettings.layered_policy import LayeredPolicyError
from search_settings_stage import stand_search_settings

MODEL = "some-embedding:278m"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


# ------------------------------------------------------------ 가짜 서버(스레드)


class _Tags(BaseHTTPRequestHandler):
    models: List[str] = []

    def do_GET(self) -> None:  # noqa: N802 — http.server 의 이름
        body = json.dumps({"models": [{"name": m} for m in self.models]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:  # 조용히
        pass


@pytest.fixture
def tags_server() -> Iterator[HTTPServer]:
    server = HTTPServer(("127.0.0.1", 0), _Tags)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()


def test_status_reads_server_and_model_as_two_facts(tags_server: HTTPServer) -> None:
    host = f"http://127.0.0.1:{tags_server.server_port}"
    _Tags.models = []
    absent = read_runtime_status(host, MODEL)
    assert (absent.server_available_flag, absent.model_available_flag) == (True, False)
    assert "not installed" in absent.detail_text
    _Tags.models = [MODEL]
    ready = read_runtime_status(host, MODEL)
    assert ready.ready_flag
    dead = read_runtime_status(f"http://127.0.0.1:{_free_port()}", MODEL)
    assert (dead.server_available_flag, dead.model_available_flag) == (False, False)
    assert dead.detail_text


# ------------------------------------------------------------ 기동기의 거절


def test_the_launcher_refuses_non_loopback_and_relative_places(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="loopback"):
        OllamaLauncher(str(tmp_path), "http://203.0.113.5:11434")
    with pytest.raises(ValueError, match="loopback"):
        OllamaLauncher(str(tmp_path), "http://127.0.0.1")  # 포트 없음
    with pytest.raises(ValueError, match="absolute"):
        OllamaLauncher("relative/dir", "http://127.0.0.1:11434")


def test_start_refuses_a_directory_without_the_runtime(tmp_path: Path) -> None:
    launcher = OllamaLauncher(str(tmp_path), "http://127.0.0.1:11434")
    with pytest.raises(FileNotFoundError, match="not installed"):
        launcher.start()


# ------------------------------------------------------------ 가짜 ollama(프로세스)

_FAKE_OLLAMA = '''#!{python}
"""가짜 ollama — serve 로 뜨면 OLLAMA_HOST 에서 /api/tags 와 /api/embed 를 답한다."""
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
root = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(root, "seen_env.json"), "w") as sink:
    json.dump({{k: os.environ.get(k) for k in (
        "OLLAMA_HOST", "OLLAMA_MODELS", "CUDA_VISIBLE_DEVICES", "OLLAMA_NUM_PARALLEL")}}, sink)
if os.environ.get("FAKE_OLLAMA_DIE"):
    sys.exit(3)
host, port = os.environ["OLLAMA_HOST"].split(":")
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self._send({{"models": [{{"name": "{model}"}}]}})
    def do_POST(self):
        n = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self._send({{"embeddings": [[1.0, 0.0] for _ in n["input"]]}})
    def _send(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
print("serving", flush=True)
HTTPServer((host, int(port)), H).serve_forever()
'''


def _install_fake_ollama(directory: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in runtime the product starts as ``<root>/<EXECUTABLE_NAME> serve`` with cwd=root.

    POSIX runs a shebang script. Windows' CreateProcess runs only a PE file, so there the stand-in is the base
    interpreter copied as ollama.exe, which then runs the ``serve`` script beside it; PYTHONHOME and PATH let the copy
    find its standard library and DLLs, and the product hands its own environment to the child.
    """
    (directory / "models").mkdir(parents=True)
    body = _FAKE_OLLAMA.format(python=sys.executable, model=MODEL)
    if sys.platform == "win32":
        base = Path(getattr(sys, "_base_executable", sys.executable))
        shutil.copyfile(base, directory / EXECUTABLE_NAME)
        (directory / "serve").write_text(body, encoding="utf-8")
        monkeypatch.setenv("PYTHONHOME", sys.base_prefix)
        monkeypatch.setenv("PATH", os.pathsep.join([str(base.parent), os.environ.get("PATH", "")]))
        return
    script = directory / EXECUTABLE_NAME
    script.write_text(body, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def fake_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    directory = tmp_path / "ollama 런타임"
    _install_fake_ollama(directory, monkeypatch)
    started: list[subprocess.Popen[bytes]] = []
    start = OllamaLauncher.start

    def track(launcher: OllamaLauncher) -> subprocess.Popen[bytes]:
        child = start(launcher)
        started.append(child)
        return child

    monkeypatch.setattr(OllamaLauncher, "start", track)
    try:
        yield directory
    finally:
        for child in started:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=10)


def test_recovery_starts_the_runtime_once_and_retries_the_same_request(
    fake_runtime: Path,
) -> None:
    host = f"http://127.0.0.1:{_free_port()}"
    runtime = ManagedEmbeddingRuntime(host, MODEL, OllamaLauncher(str(fake_runtime), host))
    calls: List[str] = []
    plain = ollama_embed_transport(host, EMBED_CONTEXT_WINDOW_TOKENS, timeout=5.0)

    def counting(model: str, texts: List[str]) -> List[List[float]]:
        calls.append("call")
        return plain(model, texts)

    transport = recovering_embed_transport(counting, runtime)

    vectors = transport(MODEL, ["가", "나"])

    assert vectors == [[1.0, 0.0], [1.0, 0.0]]
    assert calls == ["call", "call"]  # 실패 한 번 + 재시도 한 번
    assert (fake_runtime / PID_FILE_NAME).is_file()
    assert (fake_runtime / LOG_FILE_NAME).read_text(encoding="utf-8").startswith("serving")
    seen = json.loads((fake_runtime / "seen_env.json").read_text(encoding="utf-8"))
    assert seen["OLLAMA_HOST"] == host.removeprefix("http://")
    assert seen["OLLAMA_MODELS"] == str(fake_runtime / "models")
    assert seen["CUDA_VISIBLE_DEVICES"] == CPU_ONLY_ENVIRONMENT["CUDA_VISIBLE_DEVICES"]
    # 두 번째 호출은 회복 없이 바로 답한다 — 서버가 살아 있다
    assert transport(MODEL, ["다"]) == [[1.0, 0.0]]
    assert runtime.status().ready_flag


def test_a_live_server_without_the_model_is_not_restarted(
    tags_server: HTTPServer, fake_runtime: Path,
) -> None:
    _Tags.models = []
    host = f"http://127.0.0.1:{tags_server.server_port}"
    runtime = ManagedEmbeddingRuntime(host, MODEL, OllamaLauncher(str(fake_runtime), host))
    with pytest.raises(EmbeddingRuntimeError, match="does not start a second server"):
        runtime.recover()
    assert not (fake_runtime / PID_FILE_NAME).exists()


def test_a_model_absent_error_is_not_a_recovery_case(fake_runtime: Path) -> None:
    host = f"http://127.0.0.1:{_free_port()}"
    runtime = ManagedEmbeddingRuntime(host, MODEL, OllamaLauncher(str(fake_runtime), host))

    def absent(model: str, texts: List[str]) -> List[List[float]]:
        raise EmbeddingError("the embedding model is absent")

    with pytest.raises(EmbeddingError, match="absent"):
        recovering_embed_transport(absent, runtime)(MODEL, ["가"])
    assert not (fake_runtime / PID_FILE_NAME).exists()  # 띄우지 않았다


def test_a_runtime_that_dies_early_stops_with_the_log_location(
    fake_runtime: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_OLLAMA_DIE", "1")
    host = f"http://127.0.0.1:{_free_port()}"
    runtime = ManagedEmbeddingRuntime(
        host, MODEL, OllamaLauncher(str(fake_runtime), host), startup_timeout=5.0
    )

    def unreachable(model: str, texts: List[str]) -> List[List[float]]:
        raise EmbeddingUnreachableError("could not reach")

    with pytest.raises(EmbeddingError) as caught:
        recovering_embed_transport(unreachable, runtime)(MODEL, ["가"])
    text = str(caught.value)
    assert "could not reach" in text and "exited before it was ready" in text
    assert LOG_FILE_NAME in text


# ------------------------------------------------------------ 스위치(search_settings.json)


def test_the_switch_is_absent_by_default_and_loud_when_not_an_absolute_path(tmp_path: Path) -> None:
    absent = stand_search_settings(tmp_path / "absent")
    assert managed_ollama_directory_if_set(ProfileHome(absent)) is None
    assert managed_runtime("http://127.0.0.1:1", MODEL, None) is None
    blank = stand_search_settings(tmp_path / "blank", managed_ollama_directory=" ")
    with pytest.raises(LayeredPolicyError) as refused:
        managed_ollama_directory_if_set(ProfileHome(blank))
    assert "managed_ollama_directory" in str(refused.value) and str(blank / "search_settings.json") in str(refused.value)
    given = str(tmp_path / "설치" / "ollama")
    named = stand_search_settings(tmp_path / "named", managed_ollama_directory=given)
    assert managed_ollama_directory_if_set(ProfileHome(named)) == given
    assert runtime_module.EXECUTABLE_NAME == EXECUTABLE_NAME


# ------------------------------------------------------------ 두 경계


class _Error503(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self.send_response(503)
        self.end_headers()
        self.wfile.write(b"busy")

    def log_message(self, *args: object) -> None:
        pass


def test_an_http_error_answer_is_a_live_server_and_is_not_restarted(
    fake_runtime: Path,
) -> None:
    server = HTTPServer(("127.0.0.1", 0), _Error503)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        host = f"http://127.0.0.1:{server.server_port}"
        status = read_runtime_status(host, MODEL)
        assert (status.server_available_flag, status.model_available_flag) == (True, False)
        assert "HTTP 503" in status.detail_text
        runtime = ManagedEmbeddingRuntime(host, MODEL, OllamaLauncher(str(fake_runtime), host))
        with pytest.raises(EmbeddingRuntimeError, match="does not start a second server"):
            runtime.recover()
        assert not (fake_runtime / PID_FILE_NAME).exists()  # 둘째 서버를 띄우지 않았다
    finally:
        server.shutdown()


def test_a_body_timeout_after_headers_is_a_live_server(
    fake_runtime: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """819 — 헤더는 왔는데 본문 read 가 시간을 넘기면 서버는 있는 것이다. 기동 0회."""
    class _Stalled:
        def __enter__(self) -> "_Stalled":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            raise TimeoutError("BODY_TIMEOUT")

    monkeypatch.setattr(runtime_module, "open_url_bypassing_proxy_if_loopback", lambda *a, **k: _Stalled())
    host = f"http://127.0.0.1:{_free_port()}"
    status = read_runtime_status(host, MODEL)
    assert (status.server_available_flag, status.model_available_flag) == (True, False)
    assert "BODY_TIMEOUT" in status.detail_text
    runtime = ManagedEmbeddingRuntime(host, MODEL, OllamaLauncher(str(fake_runtime), host))
    with pytest.raises(EmbeddingRuntimeError, match="does not start a second server"):
        runtime.recover()
    assert not (fake_runtime / PID_FILE_NAME).exists()


def test_a_truncated_body_is_a_live_server_and_keeps_the_original_failure(
    fake_runtime: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """830 — Content-Length 100 에 본문 두 바이트: IncompleteRead 는 OSError 가 아니다."""
    import http.client
    import io

    class _Socket:
        def __init__(self, payload: bytes) -> None:
            self._stream = io.BytesIO(payload)

        def makefile(self, *args: object, **kwargs: object) -> io.BytesIO:
            return self._stream

        def close(self) -> None:
            return None

    def truncated(*args: object, **kwargs: object) -> http.client.HTTPResponse:
        response = http.client.HTTPResponse(
            _Socket(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{}")  # type: ignore[arg-type]
        )
        response.begin()
        return response

    monkeypatch.setattr(runtime_module, "open_url_bypassing_proxy_if_loopback", truncated)
    host = f"http://127.0.0.1:{_free_port()}"
    status = read_runtime_status(host, MODEL)
    assert (status.server_available_flag, status.model_available_flag) == (True, False)
    assert "could not be read" in status.detail_text
    runtime = ManagedEmbeddingRuntime(host, MODEL, OllamaLauncher(str(fake_runtime), host))

    def unreachable(model: str, texts: List[str]) -> List[List[float]]:
        raise EmbeddingUnreachableError("ORIGINAL_UNREACHABLE")

    with pytest.raises(EmbeddingError) as caught:
        recovering_embed_transport(unreachable, runtime)(MODEL, ["가"])
    assert "ORIGINAL_UNREACHABLE" in str(caught.value)
    assert "does not start a second server" in str(caught.value)
    assert not (fake_runtime / PID_FILE_NAME).exists()


def test_a_lock_failure_is_translated_and_keeps_the_original_failure(
    fake_runtime: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import contextmanager

    @contextmanager
    def never(*args: object, **kwargs: object) -> Iterator[None]:
        raise TimeoutError("LOCK_TIMEOUT")
        yield  # pragma: no cover

    monkeypatch.setattr(runtime_module, "exclusive_file_lock", never)
    host = f"http://127.0.0.1:{_free_port()}"
    runtime = ManagedEmbeddingRuntime(host, MODEL, OllamaLauncher(str(fake_runtime), host))

    def unreachable(model: str, texts: List[str]) -> List[List[float]]:
        raise EmbeddingUnreachableError("could not reach the embedding server")

    with pytest.raises(EmbeddingError) as caught:
        recovering_embed_transport(unreachable, runtime)(MODEL, ["가"])
    text = str(caught.value)
    assert "could not reach the embedding server" in text
    assert "launch lock" in text and "LOCK_TIMEOUT" in text
    assert not (fake_runtime / PID_FILE_NAME).exists()
