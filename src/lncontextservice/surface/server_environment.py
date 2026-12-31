"""server_environment — 프로세스 경계의 사실들: 서버의 정체 · env 표 · 도움말.

★**이 모듈이 프로세스 환경을 읽는 유일한 자리다**. ``os.environ`` 은
전역 상태라 아무 데서나 읽으면 «이 프로세스가 무엇에 의존하는가»가 코드 전체로
흩어지고, 그 흩어짐은 무대를 하나 늘릴 때마다 «여기선 왜 안 뜨지»로 돌아온다.
그래서 경계를 건너는 값은 여기 한 자리에서만 읽고, 다른 무대(hermes ·
:mod:`~lnhermes.surface_registry`)는 병립 구현을 두지 않고 **이 함수를 부른다** —
거절 문면도 따라서 한 벌뿐이다. 그 규율은 선언이 아니라 시험이 지킨다
(``tests/test_environment_reads.py``).

이름·판·자리표 열이 한 자리에 살고, 그 표를 읽는 셋(기동 · ``--help`` · 결손
실패 문면)이 전부 여기서 갈라진다. 배선을 적는 설치기(:mod:`~lncontextservice.installer.
wiring_intent`)와 hermes 무대도 이 이름들을 문자열로 다시 적지 않고 여기서 들여
쓴다 — 이름이 바뀌는 날 배선만 조용히 낡는 자리를 안 만든다.
"""

from __future__ import annotations

import logging
import os
from typing import Mapping, Optional, Tuple

from lncontextservice.build_version import VERSION as SERVER_VERSION
from lncontextservice.access.profile_home import ProfileHome
from lnprofilehome.profile_place import ENV_PROFILE_HOME as _SELECTOR_ENV_PROFILE_HOME
from lncontextservice.access.profile_selector import select_profile_home
from lncontextservice.access.runtime_home import RuntimeHome, runtime_home_from_environment
from lncontext.body.corpus_assembly import MEASURED_MODEL
from lncontext.search.region_embedder import model_pull_command
from lncontext.store.store_discovery import DISCOVERY_NARRATION
from lncontextservice.surface.surface_settings import SurfaceSettings
from lncontextservice.plugin_skill import MANUAL_TRANSPORT_ENV, SESSION_START_TRANSPORT

logger = logging.getLogger(__name__)

SERVER_NAME = "ln_context"
# 클라이언트가 판을 안 말하면 이것으로 답한다(말하면 그 판을 그대로 되돌린다).
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

# 프로세스 경계를 건너는 env 이름. **기본값이 없다** — 이 값들은 기계·무대마다
# 실제로 다른 것이라 코드가 기본을 발명하면 그 전제가 어느 설정에도 안 나타난다.
# 표면 예산은 여기 없다(모듈 도크의 그 자리 · surface_settings의 상수).
# 선택 env — 프로필 홈(검색 설정·정책)의 **명시 경로**. 없으면 환경 키가 ``~/.ln-context-profiles/oss/v1/<키>`` 를
# 고른다(:mod:`~lncontextservice.access.profile_selector`). 실행 영역·바이트코드 캐시는 별도 변수다
# (:mod:`~lnportableio.local_paths`).
ENV_PROFILE_HOME = _SELECTOR_ENV_PROFILE_HOME
# 선택 근거를 프로세스마다 한 번만 남기기 위한 표식.
_SELECTION_LOGGED = False
# 저장소의 자리는 **경계를 건너지 않는다** — 발견 하나로 정해지고(:mod:`~lncontext.
# surface.store_discovery`), 여기서는 도움말이 그 동작을 렌더할 뿐이다.

# 명령줄 인자 — 로그 수위는 «이 실행을 어떻게 관측하는가»의 값이라 배선이 아니라
# 부르는 한 번의 명령에 붙는다. 이름과 기본값의 SSOT가 여기고, 인자를 실제로 읽는
# :func:`~lncontextservice.surface.mcp_server.main` 과 아래 도움말이 같은 이 둘을 읽는다.
LOG_LEVEL_OPTION = "--log-level"
DEFAULT_LOG_LEVEL = "INFO"
# 프로토콜 없이 한 번 떠서 서버가 설 수 있는지만 보는 인자 — 설치기 전역 층이 배선한 인터프리터와 인자로
# 부른다. 서버가 프로토콜 앞에서 죽으면 에이전트에게는 «Connection closed» 한 줄만 남기 때문이다.
SELF_CHECK_OPTION = "--self-check"

# 검색 설정의 표 — 프로필 홈의 search_settings.json이 싣는 키와 «무엇이·왜». 도움말이 이 표를 읽는다.
# 주소는 기계마다 다른 것이라 코드가 기본을 발명하지 않는다.
SEARCH_SETTINGS_HELP: Tuple[Tuple[str, str], ...] = (
    (
        "embed_host",
        "required - address of the embedding server (ollama); search and drift read "
        "their vectors here (it has to be serving: "
        f"{model_pull_command(MEASURED_MODEL)})",
    ),
    (
        "rerank_host",
        "address of the reranker (a vLLM server with /classify) that orders "
        "retrieve_nodes candidates. Unset, retrieve_nodes answers in candidate "
        "order and says so with a warning notice.",
    ),
    (
        "managed_ollama_directory",
        "absolute directory of an installed ollama runtime (the ollama "
        "executable plus models/). When set, the server starts that ollama "
        "(CPU only, loopback host) the first time the embedding server "
        "cannot be reached, and retries once. Unset, you start ollama "
        "yourself; ln-context downloads and starts nothing.",
    ),
    (
        "embed_api_key_env, rerank_api_key_env",
        "name of the environment variable that holds the server's API key. "
        "The API key itself is refused in the file (embed_api_key, "
        "rerank_api_key).",
    ),
    (
        "embed_api_key_file, rerank_api_key_file",
        "absolute path of a file that holds the API key on one line; set "
        "this or the _env key, not both.",
    ),
    (
        "embed_api_key_header, rerank_api_key_header",
        "header that carries the API key as it is. Unset, the key goes as "
        "Authorization: Bearer <key>.",
    ),
    (
        "embed_ca_bundle, rerank_ca_bundle",
        "absolute path of a PEM file of the CAs that sign the server's https "
        "certificate, in place of the system's CAs. The check cannot be "
        "turned off.",
    ),
)


# 선택 env 의 표 — 필수 표와 같은 꼴(이름·«무엇이·왜»)이고 도움말이 같이 읽는다.
# 부재가 정상인 값만 여기 선다: 켜면 동작이 **더해지고**, 없으면 종전 그대로다.
OPTIONAL_ENVIRONMENT: Tuple[Tuple[str, str], ...] = (
    (
        ENV_PROFILE_HOME,
        "explicit profile home (search settings, policies). Without it the "
        "profile home is ~/.ln-context-profiles/oss/v1/<environment key>/, "
        "chosen by the kind of environment this is.",
    ),
)


def settings_from_environment() -> SurfaceSettings:
    """표면 예산 한 벌 — **모듈 상수 그대로**다(env를 읽지 않는다).

    이름이 ``..._from_environment`` 인 것은 부르는 자리가 «프로세스 경계에서
    조립을 세운다»는 뜻으로 쥐고 있기 때문이다. 검색 주소는 env가 아니라 search 구역에서 읽는다
    (:mod:`~lncontextservice.search_settings`).
    """
    return SurfaceSettings()


def manual_transport_from_environment() -> str:
    """MCP 연결이 명시한 매뉴얼 운반 경계를 기동에서 한 번 읽는다."""
    transport = os.environ.get(MANUAL_TRANSPORT_ENV, "instructions")
    if transport not in ("instructions", SESSION_START_TRANSPORT):
        raise ValueError(f"unknown manual transport: {transport!r}")
    return transport


def process_environment() -> Mapping[str, str]:
    """프로세스 환경의 읽기 뷰 — 경계 밖의 모듈이 «환경을 받아야» 할 때 부르는 한 자리."""
    return os.environ


def profile_home_from_environment(
    environ: Optional[Mapping[str, str]] = None
) -> ProfileHome:
    """프로필 홈 — 명시 변수가 있으면 그 경로, 없으면 환경 키가 고른 자리.

    선택의 근거는 프로세스마다 한 번 INFO 로 남긴다 — 훅처럼 호출마다 이 함수를
    지나는 자리가 로그를 되풀이하지 않게.
    """
    source: Mapping[str, str] = os.environ if environ is None else environ
    selection = select_profile_home(source)
    global _SELECTION_LOGGED
    if not _SELECTION_LOGGED:
        _SELECTION_LOGGED = True
        for line in selection.diagnostic_lines():
            logger.info("%s", line)
    return selection.home


def runtime_home_from_environment_boundary(
    environ: Optional[Mapping[str, str]] = None
) -> RuntimeHome:
    """실행 영역 — 프로세스 경계에서 읽는 자리는 여기 하나다."""
    source: Mapping[str, str] = os.environ if environ is None else environ
    return runtime_home_from_environment(source)


def usage_text() -> str:
    """``--help`` 와 기동 실패가 **같이 읽는** 문면 — 무엇이·왜 필요한지 전부.

    실패 문면이 이름만 대면 부르는 쪽은 값을 지어내게 된다(«아무 숫자나 넣어
    보자») — 그 순간 자리표 규율이 프로세스 경계에서 무너진다. 그래서
    실패도 도움말도 **왜 기본값이 없는지**까지 말한다.
    """
    lines = [
        f"{SERVER_NAME} {SERVER_VERSION} - stdio MCP server "
        "(tools/list gives the tools and their count).",
        "",
        "Run: lncontext-mcp   (or python3 -m lncontextservice.surface.mcp_server)",
        "  stdin/stdout = line-delimited JSON-RPC 2.0 · logs go to stderr.",
        "",
        "Search settings - search_settings.json in the profile home (a JSON",
        "  object; the global installer writes it). embed_host is required:",
        "  the server does not start without it. These are addresses, and an",
        "  address differs from one machine to the next, so the code does not",
        "  invent one: a value it made up would appear in no configuration",
        "  file and the next reader would have to open the source to learn it.",
        "  An edited file stands at the next search. When a server answers HTTP 401",
        "  or 403, retrieve_nodes answers without it and the notice says",
        "  embedder_auth_failed or reranker_auth_failed.",
        "",
        "  The response budgets are not here. They say how this system is",
        "  put together rather than how you want to use it, so they live as",
        "  constants beside their grounds (lncontextservice/surface/",
        "  surface_settings.py) and never cross the process boundary.",
        "",
    ]
    width = max(len(name) for name, _ in SEARCH_SETTINGS_HELP)
    lines.extend(
        f"  {name.ljust(width)}  {why}" for name, why in SEARCH_SETTINGS_HELP
    )
    lines.extend(("", "Store discovery:"))
    lines.extend(f"  {line}" for line in DISCOVERY_NARRATION)
    lines.extend(
        (
            "",
            f"Optional {MANUAL_TRANSPORT_ENV}: instructions (default) or {SESSION_START_TRANSPORT}.",
            "  Select session-start only with the Codex manual-supply hook installed.",
        )
    )
    lines.extend(
        f"Optional {name}: {why}" for name, why in OPTIONAL_ENVIRONMENT
    )
    lines.extend(
        (
            "",
            "Arguments:",
            "  -h, --help            print this text and exit (no server",
            "                        is opened, so there is no protocol on",
            "                        stdout in this mode).",
            f"  {SELF_CHECK_OPTION}          start no server: import what the server needs (numpy",
            "                        included), print «self-check ok» and exit 0, or name",
            "                        what failed on stderr and exit 1. The global installer",
            "                        runs it with the interpreter it wired.",
            f"  {LOG_LEVEL_OPTION} <level>   how loud stderr is; the "
            f"default is {DEFAULT_LOG_LEVEL}.",
            "                        A level that is not a level is "
            "refused rather",
            "                        than replaced by the default. It is "
            "an argument",
            "                        and not an environment variable "
            "because it says",
            "                        how to watch one run, not how this "
            "machine is",
            "                        wired.",
            "",
            "The index fills in the background: initialize does not wait",
            "for it, and while it fills retrieve_nodes responses carry the",
            "degraded label indexing plus the index boundary number. If the",
            "fill stops, the reason comes back as a response notice.",
        )
    )
    return "\n".join(lines) + "\n"
