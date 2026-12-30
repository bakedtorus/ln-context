"""lnhermes — hermes 호스트에 무는 **어댑터 패키지** (세션 연속 공급 2단).

본체(:mod:`lncontext`)는 «메시지 열 → 메시지 열»과 «저장소 → 재료»로 닫혀 있고,
호스트를 아는 결박은 전부 여기 산다. **``agent.*`` 를 import 하는 코드는 이
패키지에만 있다** — «호스트 결박은 본체 밖»이다. 그래서 본체 시험은
호스트 없이 완주하고, 이 패키지의 시험은 가짜 ``agent`` 스텁 하나로 완주한다.

배선은 **셋**, 그 배선을 쓰는 설명서 스킬은 한 벌이다:

1. **컨텍스트 엔진 등록** — :class:`~lnhermes.window_context_engine.
   WindowContextEngine`. 호스트가 창 예산을 넘겼다고 판단하면 부르고, 우리는
   :class:`~lncontext.window.compression_engine.WindowCompressionEngine` 에 그대로
   넘긴다.
2. **``pre_llm_call`` 주입** — 물리 세션과 compact 뒤 가상 세션, 곧 context
   epoch마다 한 번 플러그인 스킬 전문을 읽고, 그 epoch의 system prompt에
   같은 바이트로 낸다
   (:class:`~lnhermes.cold_start_supply.ColdStartSupply`). CC 훅과 **같은
   조립기**(:class:`~lncontextservice.hooks.warm_supply.WarmSupply`)가 셋째 트리거를 얻는
   것이 설계다(«CC는 세션 시작 훅과 컴팩션 언저리 훅이, hermes는 플러그인
   주입이 같은 조립기를 부른다»)에서 **Hermes 좌표 주입은 실측 뒤 철회됐다**.
   좌표와 금지문을 같은 system prompt에 둔 Qwen이 인사에 항목·개수를 누출했기
   때문이다. CC 훅의 좌표 공급은 유지하고, Hermes는 :mod:`~lnhermes.plugin_skill`
   의 스킬 전문을 :mod:`~lnhermes.warm_up_notice` 로 싣는다. 좌표는 관련 사용자
   요청 뒤 표면 도구가 계산한다.
3. **표면 도구의 문** — 0.3 표면 전량을 ``ctx.register_tool`` 로 낸다
   (:mod:`~lnhermes.surface_doors`). 세션마다 그 세션의 실행위치에서 저장소를
   **발견**해 사본에 박고(:mod:`~lnhermes.session_store`), 호출은 그 저장소의 표면
   조립으로 라우팅된다(:mod:`~lnhermes.surface_registry` — 저장소별 lazy 1회 캐시).

4. **플러그인 설명서 스킬** —
   ``lncontext/skills/software-design/ln-context-plugin/SKILL.md``. Hermes가 읽는
   external skill이면서 warm-up 설명서의 정본이고, Python 배포물에 함께 실린다.

★**셋째 배선은 v0.2 의 프레임 셋을 그대로 이식한 것이다.** hermes 의 MCP 연결은
**게이트웨이 전역**이라(서버명당 프로세스 하나 · 스폰에 세션 cwd 없음) MCP 는
hermes 의 문이 못 된다 — 그것이 v0.2 가 «인프로세스 플러그인 + 세션별 파티션 유도
+ 프로젝트별 서비스 캐시 + 플러그인 도구의 문»으로 푼 문제이고, 0.3 은 같은 프레임에
파티션 키 대신 **저장소 발견의 결과**를 세운다. 각 조각의 v0.2 대응은 그 자리의
도크가 나른다.

★**v0.2 의 배선 일곱 중 넷을 안 옮겼다.** 안 옮긴 것과 그 이유:

- **intake**(``pre_api_request``/``post_api_request`` 로 대화를 관측해 분해) —
  0.3 에서 항목을 눕히는 것은 **행위자가 도구로** 하는 일이다. 대화를 자동으로
  분해해 눕히는 층은 «누가 결정했나»를 지운다.
- **원장·durable 투영** — 같은 이유. 저장소에 쓰는 자격은 표면의 쓰기 문에 있다.
- **``/dump_context`` 커맨드** — 덤프할 세션 상태를 우리가 안 갖는다(이 어댑터는
  창을 다시 쓸 뿐 창을 보관하지 않는다).
- **세션 리뷰** — 생성 모델을 무는 자리라 본체 밖의 일이고, 그 소비처가 아직 없다.

★**«``ln_recall`` 은 같은 물음에 두 문이 선다»는 항은 정정됐다 — 반증된 가정 위에
서 있었다.** 그 논변은 «0.3 의 소환은 MCP 표면이 낸다»를 전제했는데, 그 전제는 CC
무대에서만 참이다. hermes 에서는 전역 연결과 cwd 부재가 그 문을 아예 못 세우므로
(실측), 플러그인이 표면을 안 내면 두 문이 서는 것이 아니라 **문이 0개**가 된다.
문면은 두 벌 짓지 않는다: 이름·스키마·설명·응답 직렬화·사고 경계가 전부 MCP 서버가
쓰는 그 조립(:func:`~lncontextservice.surface.tool_catalog.build_catalog` ·
:class:`~lncontextservice.surface.mcp_server.McpServer`)에서 온다.

**0.3 플러그인의 일은 창 재작성·스킬 계약과 좌표 주입·표면의 문·설명서 스킬이다.**

★**되먹임 게이트(v0.2 ``_is_our_own``)도 함께 소멸했다 — 그러나 그 실측은 남긴다.**
v0.2 는 compress 가 원문을 요약으로 갈아 끼운 뒤 **다음 턴의 히스토리에 그 요약이
유저/어시스턴트 발화 자리에 실려 오는** 것을 관측했다(영문 요약문이 유저 발화
자리에 자기 birth 를 들고 원장에 앉았다). 게이트가 필요했던 이유는 «우리 산물을
다시 **관측**하는 경로»가 있었기 때문이고, 0.3 에는 관측 경로가 없으므로(intake
미이식) 게이트도 없다. ★**주입물·마커를 다시 관측하는 경로를 여는 순간 이 게이트를
다시 지어야 한다** — 그때 키는 **무절단 관측 키**여야 한다(잘린 해시로 물으면 실제
발화가 «우리 산물»로 오인돼 조용히 빠진다). 이 문장이 그 경고의 자리다.

승계한 호스트 실측 — 각 자리의 도크가 근거를 나른다:

- **deepcopy 계약** — 호스트는 에이전트마다 엔진을 deepcopy 하고, 훅은 싱글턴에
  **한 번만** 등록된다. 그래서 훅은 받은 ``session_id`` 로 살아 있는 사본을
  되찾는다(:class:`~lnhermes.session_registry.SessionRegistry` · 상한 64). 못
  찾으면 그 세션의 기능을 내지 않을 뿐 다른 사본으로 떨어지지 않는다.
- **``on_session_end``** — 이 훅은 세션 끝이 아니라 **매 턴** 발화한다. v0.2 는
  거기서 레지스트리 항목을 지웠다가 2턴째부터 라우팅이 끊겨 축적이 조용히 죽었다.
  **그 훅에서 상태를 찢지 않는다**(누수 방어는 상한이 진다).
- **현행 ``pre_llm_call`` 은 이력과 ``is_first_turn`` 을 준다** — 주입 재료는
  여전히 **저장소뿐**이라 대화 본문은 읽지 않고, boolean 하나만 경계 사실로 쓴다.
  물리 시작 후보에서 참이면 새
  epoch이고, 거짓이면 전사를 복원한 resume라 공급을 보류한다. 성공한 압축은
  ``on_session_start(boundary_reason="compression")`` 으로 별도 경계를 주므로
  회전형·제자리형 모두 같은 공급을 재무장한다.
- **주입은 ephemeral이되 epoch-stable** — 호스트가 이번 턴 ``api_messages``
  **사본의 system prompt**에만 얹고 영속 히스토리는 안 건드린다. 첫 턴 뒤에
  사라지면 prompt prefix가 바뀌므로, 한 번 조립한 같은 바이트를 epoch의 매 턴에
  돌려준다. compact 성공은 문면이 바뀔 수 있는 새 경계다.

★**v0.2 의 ``_token_scale`` 은 어댑터가 아니라 창 패키지 안으로 옮겼다.** 그
보정은 실재하는 어긋남을 잰 것이다(한국어 원문을 cl100k 150tok ⊥
실모델 116tok = **+29% 과대**). 제거 예산과 잔존 목표 한쪽만 바꾸면 최후 하드컷과
앞 필터가 서로 다른 저울을 쓰므로, 외부 실제 토큰과 내부 계수를 동시에 보는
:class:`~lncontext.window.compression_engine.WindowCompressionEngine`이 둘을 같은
배율로 환산한다. 어댑터는 호스트 값을 그대로 넘기고, 압축 뒤 첫 provider 사용량을
같은 압축 번호에 이어 환산 추정과 실측의 차이를 관측한다.

★**배포는 별도 걸음이다** — 이 디렉토리를 hermes 의 plugins 자리에 놓는 일은 이
패키지의 코드가 아니다(:file:`plugin.yaml` 의 머리 주석).
"""

from lnhermes.plugin_registration import register
from lnhermes.window_context_engine import WindowContextEngine

__all__ = ["register", "WindowContextEngine"]
