"""트리 상태의 닫힌 어휘 — 상태 4값·잘림 사유·이상 표식.

상태는 **사건이 아니라 계산**이다(«저장은 사건, 상태는 계산») — 그래서 이 어휘는
사건 열 넷(판 열·파생·병립·이행) 어디에도 적히지 않는다. 계산의 결과가 파생 상태
표에 앉아 있기는 하지만 그 표는 진실이 아니라 사건에서 언제든 전량
재계산되는 파생물이고, 워터마크가 어긋나면 통째로 다시 선다. 표식을 **사건 열에**
저장하면 재판단을 막는다 — 막히지 않는 사본은 사본이라고 표가 스스로 말한다.

**열림과 닫힘은 비대칭이다**: 열림은 증거 하나로 확정(존재 한정) ⊥ 닫힘은
전 가지를 요구(전칭). 그래서 잘림은 닫힘 판정만 오염시키고, 오염된 자리에는
«낙관 닫힘»도 «임의 열림»도 아닌 :data:`UNKNOWN` 이 선다.

잘림 사유를 둘로 가르는 이유도 같은 규율이다 — 왜 못 봤는지가 «깊이»인지
«예산»인지는 부르는 쪽이 고칠 수 있는 것이 서로 다르다(한 «끝»으로 뭉치지
않는다).

이상 표식 셋은 **읽기가 쓰기의 성공을 가정하지 않는다**(마지막)의 실물이다.
조용히 건너뛰지 않고 표식 + loud 로그로 관측을 남긴다.
"""

from __future__ import annotations

from typing import Tuple

from lncontext.interface_text import (
    ANOMALY_CYCLE as CATALOGUE_ANOMALY_CYCLE,
    ANOMALY_DERIVATION_UNDER_SUPERSEDED,
    ANOMALY_NO_LIVING_SUCCESSOR,
    ANOMALY_TOKENS,
    STATE_OPEN,
    STATE_RESOLVED,
    STATE_SUPERSEDED,
    STATE_TOKENS,
    STATE_UNKNOWN,
    STORED_STATE_TOKENS,
    TRUNCATION_DEPTH_MAX,
    TRUNCATION_NODE_MAX,
    TRUNCATION_TOKENS,
)

# ---------------------------------------------------------------- 상태 4값
#
# ★**토큰의 정본은 카탈로그다**(:mod:`lncontext.interface_text`).
# 이 모듈이 쥐는 것은 «이 어휘가 무엇을 뜻하는가»이고, 문자열 자체는 저장 형태의
# CHECK·인자 검증·응답이 같이 읽는 값이라 한 자리에 산다.

# 자기가 열렸거나(전선) 열린 자식이 있다(그루핑) — 둘을 «열린잎» 불리언이 가른다.
OPEN = STATE_OPEN
# 자기가 매듭이거나, 유효가지 전부가 나보다 나중 번호의 매듭으로 닫혔다.
RESOLVED = STATE_RESOLVED
# 후계가 섰다(물러남) — 자기 증거라 자식을 안 본다.
SUPERSEDED = STATE_SUPERSEDED
# 못 본 가지가 있어 닫힘을 확정할 수 없다 — 잘림이 오염시키는 유일한 자리.
UNKNOWN = STATE_UNKNOWN

TREE_STATES: Tuple[str, ...] = STATE_TOKENS

# 파생 상태 표에 앉을 수 있는 것은 셋뿐이다 — 표를 세우는 계산은
# 언제나 전량을 보고 돌아 «못 본 가지»가 없으므로 :data:`UNKNOWN` 이 서는 길이
# 구조로 닫힌다. 저장 형태의 CHECK와 행 값객체가 같은 이 어휘를 읽는다.
STORED_TREE_STATES: Tuple[str, ...] = STORED_STATE_TOKENS

# ---------------------------------------------------------------- 잘림 사유

TRUNCATED_BY_DEPTH = TRUNCATION_DEPTH_MAX
TRUNCATED_BY_BUDGET = TRUNCATION_NODE_MAX

TRUNCATION_REASONS: Tuple[str, ...] = TRUNCATION_TOKENS

# ---------------------------------------------------------------- 이상 표식

# 현재-축 순환 — 트리성이 깨졌다(쓰기 검증이 막는 자리가 뚫린 흔적).
ANOMALY_CYCLE = CATALOGUE_ANOMALY_CYCLE
# 물러난 노드 아래 신규 파생 — 이행이 자식 전부를 옮기므로, 물러난 뒤에
# 남아 있는 현재-자식은 이행 **후에** 매달린 것뿐이다.
ANOMALY_NEW_DERIVATION_UNDER_SUPERSEDED = ANOMALY_DERIVATION_UNDER_SUPERSEDED
# 자식이 전부 물러났는데 살아 있는 후계가 그 자리에 없다 — 후계는 «같은 현재
# 부모»(R21)라 정상이면 형제로 서 있어야 한다. 비면 전선이 증발한 것이다.
ANOMALY_SUCCESSORLESS_BRANCHES = ANOMALY_NO_LIVING_SUCCESSOR

TREE_ANOMALIES: Tuple[str, ...] = ANOMALY_TOKENS
