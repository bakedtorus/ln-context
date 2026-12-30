"""hooks — 호스트 세션에 **연속을 공급하는** 훅 세트 (세션 연속 공급 1차분).

호스트 세션은 컴팩션과 긴 작업 구간을 건너며 «해야 할 일»을 잃는다. 이 패키지가
그 구간을 잇는다 — 세션 컨텍스트를 두 가지로 데운다:

1. **열린 잎의 지도** — 남은 일의 압박. 압박이 내려가는 길은 반성 매듭뿐이다.
2. **마지막 문서화 이후의 대화** — 다음 문서화의 재료. 문서화가 선 구간은 구조가
   대신 기억하므로 접힌다.

★**주입은 골격 하나에 트리거 여럿**: 첫 warm-up(`SessionStart` source=startup)과
컴팩션 후 재공급(source=compact/clear)이 **같은 조립기**(:class:`~lncontext.
hooks.warm_supply.WarmSupply`)를 부른다. 공용 조립기와
:class:`~lncontextservice.hooks.session_supply_notice.SessionSupplyNotice`는 좌표 데이터의
한 벌이고, 호스트 전용 실행 규율은 그 바깥 봉투의 몫이다. 재료를 호스트마다 다시
만들면 같은 저장소를 다른 순간에 읽어 모델이 둘로 읽는다.

★**창을 줄이는 어느 판정에도 생성 모델의 좌석은 없다 — 전부 계산이다.** 지도는
그래프 계산이고(:class:`~lncontext.body.todo_map.TodoMap`), 파일 접근 목록은
경로별 최신 상위 N이며, 문서화 경계는 «등재류 도구 호출의 마지막 사건»이다.
그래서 이 패키지는 **임베더도 네트워크도 안 문다** — 조립 경로가 임베더를
요구하면(:meth:`~lncontextservice.surface.service_assembly.ServiceAssembly.open`) 하위
부품을 직접 조립해 우회한다.

무대별 번역:

| 훅 | 무엇을 하나 |
|---|---|
| `PostToolUse` | 파일 도구의 경로를 저장소 옆 관측 파일에 append(항목 아님·DB 밖) |
| `SessionStart` | 공용 조립기의 주입물을 만든다(resume은 제외 — 중복). CC는 평문, Codex는 `hookSpecificOutput` JSON 봉투로 stdout에 낸다. 공급하는 source(startup·clear·compact·미지)는 같은 기점에 기실림 장부 리셋 표식을 찍는다 |
| `UserPromptSubmit` | 발화를 나눠 찾은 node를 턴 앞에 넣는다. Antigravity는 `PreInvocation`, Hermes는 `pre_llm_call` 이다 |
| `PreCompact` | 창 재작성이 불가능하므로 **보존 지시**를 낸다 |

★**훅 공통 규율 = 항상 exit 0**: payload 파싱 실패·저장소 부재·내부 예외 전부
삼킨다 — 훅이 죽으면 그 실패가 사용자 턴에 튄다. 삼키되 **조용히는 아니다**:
저장소 옆 ``hooks.log.<slot>``(자리가 없으면 stderr)가 예외 전문을 받는다.

★**앞 세대(`legacy2/`) 소스는 읽기 참고만이고 import 하지 않는다** — 이 패키지의
코드는 0.3 부품(:mod:`~lncontext.store.store_discovery`·:mod:`~lncontext.body.
todo_map`)으로 다시 쓴 것이다.
"""
