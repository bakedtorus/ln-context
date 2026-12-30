"""window — 호스트 창을 **결정론으로** 다시 쓰는 압축 엔진 (세션 연속 공급 2단).

1단(:mod:`~lncontextservice.hooks`)이 세션 **시작**에 연속을 공급한다면, 이 패키지는
세션이 **한창일 때** 창이 예산을 넘긴 그 순간에 부른다. 호스트(hermes)가
«메시지 열(list[dict])»을 주면 «다시 쓴 메시지 열»을 돌려주는 것이 전부다.

★**생성 모델의 좌석이 없다.** LLM 호출 0·네트워크 0·서드파티 의존 0(``tiktoken``
은 있으면 쓰고 없으면 글자 추정으로 내려앉는 **선택적** 계수기다). 무엇을 접을지
고르는 모든 판정이 계산이다 — tier·파일 최신성·내용 해시·항목 좌표(계층 조회와
순서 비교뿐). 요약을 생성해 끼워 넣는 자리(v0.2 ``ReconstructFilter`` Pass 1)는
**이식하지 않았다**: 그 자리에 앉는 것은 항목이지 요약문이 아니다
(:class:`~lncontext.window.filter_item_fold.ItemFoldFilter`).

★**호스트를 import 하지 않는다.** ``agent.*`` 를 무는 결박은 2단의 어댑터
패키지의 몫이고, 여기는 «메시지 열 → 메시지 열» 하나로 닫힌다. 호스트 스키마를
아는 자리도 한 곳뿐이다 — :class:`~lncontext.window.message_formatter.
MessageFormatter` 포트와 그 구현체.

★**저장소도 import 하지 않는다.** 창 압축이 항목 계층을 눈금으로 쓰게 된 뒤에도
저장소 지식의 자리는 포트 하나다 — :class:`~lncontext.window.
item_coordinate_port.ItemCoordinatePort` 와 그 값 객체·가짜 구현체가 여기 살고
진짜 구현체는 어댑터에 산다. 포트가 답을 못 하면 좌표를 읽는 세 층이 무동작하고
그 사실이 크게 적힌다.

편성(:class:`~lncontext.window.compression_engine.WindowCompressionEngine`):

| 자리 | 무엇을 하나 |
|---|---|
| 0) 분할 | 보호창(head·tail·마지막 짝·skill 그룹)을 떼고 **창 유래 표**(파일 최신성·접근점 구간)를 계산 |
| 1) 저가치 | 호스트 합성 비계·빈 assistant 제거 |
| 2) reasoning | reasoning 칸 제거 |
| 3) 툴콜 | 접근점 그룹은 면제 · 탐색 그룹은 번호를 마커로 남기고 접기 · T1 → T2-stale → T2-fresh(그룹은 원자) |
| 4) 문서 stale | T3 경로별 최신 외 제거(예산 밖) |
| 5) 반복 유저 턴 | 같은 내용 해시의 유저 마커 중 최신 외 제거 |
| 6) 항목 접기 | 같은 번호의 옛 판 제거 + 거리 0보다 먼 구간을 마커 하나로 접기(예산 밖) |
| 7) 비상 절단 | 예산 미달이면 보호구역의 큰 tool 결과를 앞머리만 남김 |
| 8) 뼈대 프룬 | 예산이 여전히 미달이면 접근점 결과·보호·마커만 남기고 사이를 오래된 것부터 제거 |
| 9) 최후 하드컷 | 최신부터 target까지 **원자 단위로** 담고 나머지 제거 |

★**splice 단일 권한**: 창을 줄이는 모든 편집은 :class:`~lncontext.window.
message_splicer.MessageSplicer` 하나를 지난다 — 예산 차감·보호 마스크 거부·기록이
그 한 자리에 있다. 필터가 리스트를 직접 수술하면 «누가 무엇을 왜 지웠나»가
아무 데도 안 남고, 예산은 세는 곳과 쓰는 곳이 갈린다.

★**슬롯은 위치가 아니라 성질로 판별한다**: ``is_splitter``·``is_emergency``
(:class:`~lncontext.window.window_filter.WindowFilter`). v0.2 의 체인은 «마지막
원소 = 주입 필터»라는 위치 마법을 갖고 있어서, 목록 끝에 필터를 하나 더하면 그
필터가 조용히 주입 슬롯이 됐다. 0.3 에는 위치 마법이 0이다.

★**앞 세대(`legacy2/`) 소스는 읽기 참고만이고 import 하지 않는다** — 여기 코드는
0.3 규격으로 다시 쓴 것이다(유령 노브 미이식·전이기 폴백 미이식·관측 전용 필터
미이식).
"""
