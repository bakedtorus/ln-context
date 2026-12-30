"""제품이 정한 stage·역할의 식별자 — 뜻 없는 글자이고 한 번 정하면 바뀌지 않는다.

저장소 밖에서도 같은 stage 를 가리키므로 값을 고치거나 다른 stage 에 다시 쓰지 않는다. 이름은 여기 없다 —
:mod:`lncontext.body.product_stages` 가 첫 이름을 준다. 아무것도 import 하지 않는 잎이다.
"""

from __future__ import annotations

PROJECT_ID = "stg_3pvfpazkes"
GENERATION_ID = "stg_mcpkgqg9kr"
IDEA_ID = "stg_tvewj5sq90"
IDEA_REFLECTION_ID = "stg_1kws342e76"
PROBE_ID = "stg_j0k7s64zzw"
PROBE_REFLECTION_ID = "stg_x1bdss81ss"
POTENTIAL_PROBLEM_ID = "stg_2ww5t2ddtk"
POTENTIAL_PROBLEM_REFLECTION_ID = "stg_m0yyh0vf0n"
CONCEPT_ID = "stg_fkc2jcet1d"
STRUCTURE_ID = "stg_kbcpaq0f31"
BEHAVIOUR_ID = "stg_y7wxyg9y8x"
IMPLEMENTATION_ID = "stg_faf6thfsjp"
INTEGRATION_ID = "stg_tn2e7mntac"
REFLECTION_ID = "stg_98yx1axq6b"
# the noun vocabulary a concept names its subjects and objects by, a chain of its own, and its
# closing.
NOUN_ID = "stg_nq4v8w2k6r"
NOUN_REFLECTION_ID = "stg_r6k3vn9q2x"

DESIGNER_ID = "role_skmsmb8zgz"
IMPLEMENTER_ID = "role_rcdcat94yd"
REVIEWER_ID = "role_cbemff618z"

PRODUCT_STAGE_IDS = (
    PROJECT_ID, GENERATION_ID, IDEA_ID, IDEA_REFLECTION_ID, PROBE_ID, PROBE_REFLECTION_ID, POTENTIAL_PROBLEM_ID,
    POTENTIAL_PROBLEM_REFLECTION_ID, CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, IMPLEMENTATION_ID, INTEGRATION_ID,
    REFLECTION_ID, NOUN_ID, NOUN_REFLECTION_ID,
)
PRODUCT_ROLE_IDS = (DESIGNER_ID, IMPLEMENTER_ID, REVIEWER_ID)

__all__ = [name for name in dir() if name.endswith(("_ID", "_IDS"))]
