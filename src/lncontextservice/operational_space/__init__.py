"""operational_space — 저장소 옆·프로필 홈·실행 영역에 쌓이는 **운용 자료**의 정책과 유계화.

운용 자료는 정본 DB 가 아니면서 오래 사는 파일이다(진단 로그·관측 열·수요 열·색인
쌍·임베딩 캐시·접수 장부). 이 층은 여섯으로 갈린다:

- :mod:`~lncontextservice.operational_space.space_policy` — 공간마다 생산자·소비자·잠금
  소유자·보존 목적·회수 근거·회수 뒤 복구를 **한 표**로 선언하고, 슬롯 블록 한도의
  값 객체와 기본값을 둔다. 데이터뿐이고 아무 모듈도 import 하지 않는다 — 작성자가
  이 표에서 제 기본 한도를 읽으므로, 표가 작성자를 import 하면 순환이 된다.
- :mod:`~lncontextservice.operational_space.log_retention` — 저장소 옆 ``log_retention.json``
  이 기본 한도를 덮는 설정 읽기. 의존은 이 모듈 → 표.
- :mod:`~lncontextservice.operational_space.slot_block_log` — 여러 프로세스가 덧붙이는
  줄 로그의 **슬롯 블록 회전**. 한도와 시계는 인자로 받는다(설정을 모른다).
- :mod:`~lncontextservice.operational_space.legacy_log_backup` — 옛 형식 로그 파일을 같은 폴더의
  백업 디렉터리 ``<이름>.legacy-<시각>/`` 로 옮기기와 그 디렉터리를 찾아 재기.
  슬롯 블록 로그·진단·세션 공급이 이것을 부르고, 이것은 아무것도 부르지 않는다.
- :mod:`~lncontextservice.operational_space.slot_block_log_handler` — 자식 프로세스의 파이썬
  로깅을 슬롯 블록 로그의 JSON 줄로 보내는 핸들러와 그 seam.
- :mod:`~lncontextservice.operational_space.space_diagnosis` — 공간마다 크기·보호량·회수
  가능량·보류 사유·보존 기간을 **원문 없이**(슬롯의 첫 줄만) 답하는 읽기 전용 진단.
  자리를 찾으려고 각 생산자의 이름 상수를 읽으므로 의존은 진단 → 생산자 → 표 한
  방향이다.

★**회수는 이 층에 아직 없다**: 진단 로그의 회전만 선다. 나머지 공간의 회수는 표가
그 조건을 선언할 뿐이고, 조건을 입증하는 구현이 서기 전에는 아무것도 지우지 않는다.
옛 이름 바꾸기 회전의 파일도 지우지 않는다 — 새 블록이 그것을 백업 디렉터리로 옮기고,
진단이 그 디렉터리를 회수 가능량으로 보이며, 세션 첫머리의 좌표 주입이 디렉터리가 있는
동안 알린다. 삭제는 사람의 일이다.
"""
