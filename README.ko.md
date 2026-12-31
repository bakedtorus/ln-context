# ln(context)

[English](README.md)

ln(context)는 무엇을 결정했고, 어떻게 설계했으며, 무엇을 구현했고, 테스트 결과가 어떠했는지와 같은 프로젝트의 핵심 기록을 경량 로컬 데이터베이스에 저장해 코딩 에이전트가 작업하면서 직접 읽고 쓸 수 있게 합니다. 새 세션이나 다른 에이전트, 또는 컨텍스트 압축(compaction) 이후의 같은 에이전트도 코드의 배경을 추측하지 않고 원래의 의사결정과 근거를 찾아 확인할 수 있습니다.

모든 구성 요소는 로컬 머신에서 동작합니다. 프로젝트마다 SQLite 저장소 하나를 두고, 에이전트용 MCP 서버와 검색용 로컬 임베딩 모델을 함께 사용합니다. 별도 계정이나 클라우드 서비스, 텔레메트리는 전혀 필요하지 않습니다.

프로젝트 표기명은 **ln(context)**이며, 패키지명과 명령어 이름은 `ln-context`입니다.

## 다른 메모리 도구와 다른 점

대부분의 에이전트 메모리는 파편화된 메모를 저장해 두고 유사해 보이는 항목만 검색합니다. 반면 ln(context)는 **작업의 구조와 근거**를 기록합니다.

- **단순 메모 모음이 아닌 트리 구조.** 모든 노드(node)는 자신이 파생된 상위 노드 아래에 계층적으로 연결됩니다: `generation → concept → structure → behaviour → implementation → integration → reflection`. 테스트 근거에서 그 근거가 뒷받침하는 상위 의사결정까지 거슬러 올라갈 수 있고, 반대로 의사결정에서 아직 완료되지 않은 하위 작업까지 추적할 수 있습니다.
- **미완료 작업의 자동 계산.** `get_unresolved_leaves`와 `get_waiting_work`가 트리 구조 자체에서 아직 끝나지 않은 작업을 계산합니다. 별도의 상태 필드(status field)를 수동으로 유지 관리할 필요가 없습니다.
- **불변 이력 보존.** 확정된 노드는 직접 덮어쓰지 않고 불변(immutable) 이력으로 보존됩니다. 내용을 바꿔야 할 때는 새 노드로 대체하며 기존 본문은 그대로 유지되고, 인용(citation)은 참조 시점의 특정 리비전(revision)을 가리킵니다.
- **기록 전 기존 맥락 대조.** 초안(draft)을 생성하면 확정 전에 유사한 기존 노드와 트리 내 위치를 함께 반환하므로, 중복이나 모순을 초기에 발견할 수 있습니다.
- **역할 분리.** 설계자(designer), 구현자(implementer), 리뷰어(reviewer)가 각기 다른 단계(stage)를 작성하므로, 구현한 주체가 스스로 완료 판정을 내리지 않습니다.
- **유연한 프로세스 정의.** 단계(stage)와 역할(role)은 코드에 고정되지 않고 저장소 내부 데이터로 관리됩니다. 기본 템플릿(`software_design`, `project`, `research`)으로 시작한 뒤 `lncontext-stages`로 팀의 워크플로에 맞게 변경할 수 있습니다.

## 5분 만에 시작하기

Python 3.11 이상과 [Ollama](https://ollama.com)가 필요합니다.

```console
$ python -m pip install git+https://github.com/bakedtorus/ln-context.git
$ ollama pull embeddinggemma-2:270m-q8_0-text

$ python -m lninstaller              # 머신당 한 번: 설치된 에이전트를 탐색해 자동으로 연동합니다
$ cd /path/to/your/project
$ python -m lninstaller project      # 프로젝트당 한 번: .ln_context/ 디렉터리와 온보딩 안내 블록을 생성합니다
```

해당 프로젝트에서 에이전트를 다시 시작한 뒤 *"여기서 SQLite를 선택한 이유를 기록해 줘"*라고 요청해 보세요. 이후 새 세션에서 *"스토리지에 대해 어떻게 결정했지?"*라고 물어보면 기록된 내용을 찾아 답해 줍니다.

패키지를 별도로 설치하지 않고 소스 체크아웃에서 바로 실행할 수도 있습니다.

```console
$ git clone https://github.com/bakedtorus/ln-context && cd ln-context
$ python -m pip install numpy
$ PYTHONPATH=src python -m lninstaller
$ cd /path/to/your/project && PYTHONPATH=/path/to/ln-context/src python -m lninstaller project
```

두 설치 명령 모두 여러 번 다시 실행해도 안전합니다. 사용자가 직접 수정한 설정값은 덮어쓰지 않고 그대로 보고합니다. 세부 주제는 `python -m lninstaller help <topic>`으로 하나씩 확인할 수 있습니다.

**사용자 계정당 하나의 설치본만 연동하세요.** ln(context)의 모든 설치본은 에이전트 설정에서 동일한 이름(MCP 서버 `ln-context`, 훅 런처 `ln-context-hook`)을 사용합니다. 두 설치본을 동시에 연동하면 MCP 서버와 훅이 서로 다른 설치본을 가리키게 될 수 있습니다. 다른 설치본으로 전환할 때는 먼저 새 설치본의 실행 파일 디렉터리를 `PATH`에서 이전 설치본보다 앞에 배치하세요. 에이전트는 `ln-context-hook`을 `PATH`에서 탐색하므로, 이 순서를 맞추지 않으면 MCP 서버만 전환되고 훅은 이전 설치본을 계속 실행하게 됩니다. 그다음 새 설치본의 전역 설치 명령에 `--rewire` 옵션을 붙여 실행하세요.

```console
$ python -m lninstaller --rewire
```

## 에이전트 연동

| 에이전트 | 연동 방식 | 설치 후 확인 사항 |
|---|---|---|
| **Claude Code** | `~/.claude.json`의 MCP 서버, `~/.claude/settings.json`의 훅 | 새 세션을 열면 `/mcp` 목록에 서버가 표시됩니다 |
| **Codex** | `~/.codex/config.toml`의 MCP 서버, `~/.codex/hooks.json`의 훅 | `/hooks`에서 훅을 한 번 승인합니다 |
| **Antigravity** (앱, CLI, IDE) | 셋이 함께 쓰는 `~/.gemini/config/mcp_config.json` 및 `hooks.json` | 새 대화를 시작합니다. 앱이나 IDE가 켜져 있었다면 먼저 다시 실행합니다 |
| **Hermes** | 디렉터리 플러그인(이 저장소의 로컬 체크아웃) | 아래 설명 참고 |

각 에이전트의 설정 파일이 생성되어 있어야 하므로, 전역 설치 명령(`python -m lninstaller`)을 실행하기 전에 각 에이전트를 먼저 한 번 실행해 두세요. 훅은 새 세션에 미완료 작업 현황 맵을 제공하고, 사용자 프롬프트와 연관된 노드를 컨텍스트에 함께 첨부하며, 어떤 세션이 무엇을 기록했는지 추적하고, 에이전트에게 기록 시점을 안내합니다. 훅이 직접 노드를 기록하지는 않습니다.

**Antigravity**는 한 대화에서 폴더를 여러 개 열 수 있고, 앱에서는 모든 대화가 MCP 서버 하나를 함께 씁니다. 훅이 대화마다 어떤 폴더를 열었는지 서버에 알려 주므로, 각 대화는 자기 프로젝트의 저장소에 연결됩니다.

- 대화의 작업 디렉터리를 먼저 봅니다. 그곳에 저장소가 있으면 그 저장소를 씁니다.
- 없으면 워크스페이스 폴더들을 살펴봅니다. 저장소가 하나로 모이면 그 저장소를 씁니다. 같은 프로젝트의 워크트리는 하나로 셉니다.
- 저장소가 여러 개면 ln(context)는 아무것도 고르지 않고, 폴더 목록과 함께 호출을 거절합니다. 주 프로젝트의 폴더를 작업 디렉터리로 열거나 프로젝트마다 대화를 따로 여세요. 다른 프로젝트의 기록은 읽기 도구의 `project_text` 인자로 읽을 수 있습니다.

**Hermes**는 MCP 연결에 세션의 작업 디렉터리(working directory)가 전달되지 않으므로 플러그인 방식으로 연동합니다. 이 저장소의 체크아웃을 `$HERMES_HOME/plugins/ln_context`에 배치하고 `ln_context` 플러그인을 활성화한 뒤, 읽기 전용 스킬 디렉터리인 `<checkout>/src/lncontext/skills`를 `skills.external_dirs`에 추가하세요. `embed_host`는 Hermes의 `config.yaml` 내 `plugins.entries.ln_context` 항목 아래에 설정합니다.

## 로컬 검색

`retrieve_nodes`는 벡터 유사도와 키워드 인덱스(한국어·영어)를 함께 사용합니다. 벡터는 로컬 머신의 Ollama가 생성하며 저장소와 같은 경로에 캐시됩니다. Ollama가 응답하지 않으면 키워드 검색으로 폴백(fallback)하며, 그 사실을 응답에 명시합니다.

서버 주소는 프로필 홈 디렉터리의 `search_settings.json`에서 관리합니다. 전역 설치 명령을 실행하면 해당 파일의 경로가 출력되고 `embed_host` 값이 자동으로 채워집니다.

```json
{
  "embed_host": "http://localhost:11434",
  "rerank_host": "http://localhost:8000"
}
```

`rerank_host`는 선택 항목으로, 검색 후보의 순위를 재정렬(rerank)하는 vLLM `/classify` 엔드포인트 주소입니다. 검색할 때마다 설정 파일을 다시 읽으므로 값을 수정해도 서버를 재시작할 필요가 없습니다. 로컬 머신 외부의 주소를 지정하면 노드 본문이 해당 주소로 전송되므로 주의하세요.

### HTTPS와 API 키를 사용하는 원격 서버

게이트웨이 뒤에 있는 Ollama나 vLLM 서버는 API 키를 요구하거나 사설 CA가 발급한 인증서를 사용할 수 있습니다. 서버마다 `embed_` 또는 `rerank_` 접두사가 붙은 선택 설정 키 네 개를 제공합니다.

```json
{
  "embed_host": "https://embed.example.com",
  "embed_api_key_env": "EMBED_API_KEY",
  "embed_ca_bundle": "/etc/ssl/private-ca.pem",
  "rerank_host": "https://rerank.example.com",
  "rerank_api_key_file": "/run/secrets/rerank_api_key",
  "rerank_api_key_header": "X-API-Key"
}
```

| 설정 키 | 역할 |
|---|---|
| `embed_api_key_env`, `rerank_api_key_env` | API 키가 담긴 환경 변수의 이름 |
| `embed_api_key_file`, `rerank_api_key_file` | API 키를 한 줄로 저장한 파일의 절대 경로 |
| `embed_api_key_header`, `rerank_api_key_header` | API 키 원문을 전송할 헤더 이름. 지정하지 않으면 `Authorization: Bearer <key>`로 전송합니다 |
| `embed_ca_bundle`, `rerank_ca_bundle` | 서버 인증서를 서명한 CA의 PEM 파일 절대 경로. 시스템 CA 대신 이 파일로 인증서를 검증합니다 |

서버마다 `_env`와 `_file` 중 하나만 지정하세요. 설정 파일에 API 키를 평문으로 적는 `embed_api_key`와 `rerank_api_key`는 허용하지 않으며, 인증서 검증을 끄는 옵션도 제공하지 않습니다. `http`에서는 API 키가 암호화되지 않은 채 전송되므로 원격 주소에는 `https`를 사용하세요. 키 파일을 바꾸면 다음 검색부터 바로 적용되지만, 같은 경로에서 CA 번들 파일의 내용만 바꾼 경우에는 저장소의 소유 프로세스를 다시 시작해야 적용됩니다.

서버가 HTTP 401 또는 403으로 응답해도 `retrieve_nodes`는 검색 결과를 반환합니다. 임베딩 서버가 인증을 거절하면 `embedder_auth_failed` 사유와 함께 키워드 검색 결과를, 리랭커가 인증을 거절하면 `reranker_auth_failed` 사유와 함께 재정렬하지 않은 결과를 반환합니다. 이때 고지에는 서버 주소, 설정 파일 경로, 점검할 설정 키가 표시됩니다. Hermes에서는 플러그인 항목에 같은 키를 설정합니다. 자세한 내용은 `python -m lninstaller help embedding`에서 확인할 수 있습니다.

## 데이터 및 설정 경로

| 경로 | 역할 |
|---|---|
| `<project>/.ln_context/` | 프로젝트별 저장소, 검색 인덱스, 로그 (Git 추적 제외) |
| `<project>/ln_context_backup/` | `export_to_backup`이 생성하는 텍스트 백업 (Git으로 이력을 추적하려면 커밋) |
| `~/.ln-context-profiles/oss/v1/<environment>/` | 검색 설정 및 머신 전역 정책 |
| `~/Library/Caches/ln-context-oss/`, `$XDG_RUNTIME_DIR/ln-context-oss`, `%LOCALAPPDATA%\ln-context-oss\` | 잠금 파일(lock), 로컬 소켓, 런타임 로그 |

표의 마지막 두 경로는 `LN_CONTEXT_PROFILE_HOME`, `LN_CONTEXT_RUNTIME_HOME`, `LN_CONTEXT_CACHE_HOME` 환경 변수로 변경할 수 있습니다.

이 에디션은 로컬 저장소만 직접 엽니다. `.ln_context/` 안에 `connection.json`이나 `managed_by.json`이 있으면 원격 서버가 관리하는 저장소이며, 본문이 봉인(sealed)된 저장소는 해당 봉인을 적용한 에디션에 속합니다. 이러한 저장소를 만나면 ln(context)는 사유와 해결 방법을 명시해 열기를 거절하며, 저장소 내부 파일은 일절 수정하지 않습니다.

유실된 저장소를 복구하거나 분기된 두 저장소를 병합하는 절차는 `python -m lninstaller help backup`에서 확인할 수 있습니다.

## 아키텍처

```text
 Claude Code   Codex   Antigravity          Hermes
      │  MCP (stdio) + hooks │                │ plugin
      ▼          ▼           ▼                ▼
   MCP server processes (one per session)   lnhermes
      └──────────┬───────────┘                │
                 ▼  local socket              │ in-process
        one owner process per store           │
                 └──────────────┬─────────────┘
                                ▼
       lncontext — tree, revisions, drafts, search, backup
                                ▼
              .ln_context/store.sqlite3  +  index/
```

여러 세션은 단일 소유 프로세스(owner process)를 공유합니다. 소유 프로세스는 요청 시 자동으로 기동되어 쓰기 작업을 직렬화하고, 일정 시간 유휴(idle) 상태가 유지되면 종료됩니다. 하나의 저장소를 두 프로세스가 동시에 열 수는 없으므로, 소유 프로세스가 저장소를 점유하고 있는 동안에는 같은 프로젝트의 Hermes 세션 접근이 거절되며 그 반대도 마찬가지입니다.

| 패키지 | 역할 |
|---|---|
| `lncontext` | 저장소, 트리 모델과 규칙, 검색, 백업·복구, 컨텍스트 창 압축 |
| `lncontextservice` | MCP 도구, 훅, 소유 프로세스, 에이전트 연동 |
| `lnhermes` | Hermes 플러그인 |
| `lninstaller`, `lninstallbase` | 설치기(installer) |
| `lnservicepattern`, `lnmpmc` | 로컬 서비스 및 프로세스 간 메시징 프리미티브 |
| `lnsealedrecord` | 디스크 기반 벡터 인덱스 |
| `lnportableio`, `lnprofilehome`, `lnsettings` | 크로스 플랫폼 파일 입출력 및 환경별 설정 |

제공되는 CLI 명령어는 `lncontext-mcp`(MCP 서버, `--self-check` 옵션으로 설치 상태 점검), `lncontext-stages`(단계 정의 관리), `lncontext-archive`(백업 및 복원), `lncontext-recovery`(복구 병합)입니다.

## 기여 및 라이선스

기여 안내 사항은 [CONTRIBUTING.md](CONTRIBUTING.md)에서, 버전별 변경 이력은 [CHANGELOG.md](CHANGELOG.md)에서 확인할 수 있습니다.

이 프로젝트는 [Apache License 2.0](LICENSE)에 따라 배포됩니다. Copyright 2026 BakedTorus. 자세한 고지 사항은 [NOTICE](NOTICE)를 참고하세요.
