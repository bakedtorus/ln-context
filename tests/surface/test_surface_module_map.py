"""표면의 모듈 지도 — 쪼개도 **밖에서 본 이름은 그대로**여야 한다.

역할별로 모듈을 갈랐을 때 조용히 깨질 수 있는 자리는 셋이고, 셋 다 «부르는 쪽이
이름으로 무는 것»이다: 조립이 세우는 :class:`WriteSurface` 의 생성자 인자 이름,
문의 꼴 선언이 사는 자리, 프로세스 경계의 env 표. 여기에 콘솔 스크립트가 무는
엔트리 하나를 더해 넷을 잠근다 — 이름이 옮겨 갔다는 사실은 import 실패가 아니라
**이 시험**이 먼저 말해야 한다.
"""

from __future__ import annotations

import inspect

from lncontextservice.surface import server_environment, write_shapes
from lncontextservice.surface.mcp_server import main
from lncontextservice.surface.request_shape import RequestShape
from lncontextservice.surface.write_surface import WriteSurface

# 조립(:class:`~lncontextservice.surface.service_assembly.ServiceAssembly`)이 키워드로
# 넘기는 이름 전량. 순서까지 적는 이유는 위치 인자로 부르는 자리도 깨지지 않게.
_CONSTRUCTOR_PARAMETERS = (
    "writer",
    "corpus",
    "confrontation",
    "drift_meter",
    "companion",
    "expiry",
    "settings",
    # 신뢰 수준 조회.
    "levels",
    # verdict 문이 싣는 처분 값 — 쓰기 어휘의 유일한 값.
    "verdict_value",
    "clock",
    "delivered",
    "maps",
    "catchup",
    "session_writes",
    # 역할 경계 seam 과 쓰기 집합 칸.
    "role_seam",
    "role_slot",
            "retired_stages",
    # 대면 응답이 가리키는 번호들의 상태를 한 번에 읽는 문.
    "node_states",
    # 프로젝트 사이 메시지의 문 둘이 닿는 자리.
    "message_places",
    # 지금 정의의 설계자의 stage — 넘친 본문의 거절이 본다.
    "designer_stages",
    # 대면 정책을 읽는 함수 — 대면을 부르는 문이 op 앞에서 확인한다.
    "confrontation_policy",
    # 대면 히트의 일 상태 칸을 get_nodes 와 같은 계산으로 읽는 뷰.
    "waiting",
)

# 문의 표시 이름은 그 문의 이름이다 — 거절을 읽은 쪽이 곧바로
# 되짚을 수 있게, 라벨과 광고된 tool 이름이 같은 낱말로 선다.
_DOOR_NAMES = {
    "CREATE_DRAFT": "create_draft",
    "COMMIT_DRAFT": "commit_draft",
    "MODIFY_AND_COMMIT_DRAFT": "modify_and_commit_draft",
    "COMMIT_DRAFT_AS_VERDICT": "commit_draft_as_verdict",
    "MODIFY_AND_COMMIT_DRAFT_AS_VERDICT": (
        "modify_and_commit_draft_as_verdict"
    ),
    "DISCARD_DRAFT": "discard_draft",
    "MOVE_SUBTREE": "move_subtree_if_none_resolved",
    "MOVE_LEAF_TO_OTHER_STAGE": "move_leaf_to_other_stage",
    "SUPERSEDE": "supersede_node_by_newer_leaf",
}

_SHAPE_NAMES = (
    "COMMIT_DRAFT_SHAPE",
    "COMMIT_DRAFT_AS_VERDICT_SHAPE",
    "DISCARD_DRAFT_SHAPE",
    "MOVE_SUBTREE_SHAPE",
    "MOVE_LEAF_TO_OTHER_STAGE_SHAPE",
    "SUPERSEDE_SHAPE",
)


def test_the_write_surface_constructor_keeps_its_parameter_names() -> None:
    """협력자를 안으로 쪼개도 **받는 이름은 그대로**다(조립이 안 바뀐다)."""
    signature = inspect.signature(WriteSurface.__init__)
    names = tuple(signature.parameters)
    assert names[0] == "self"
    assert names[1:] == _CONSTRUCTOR_PARAMETERS


def test_the_door_names_and_shapes_live_in_write_shapes() -> None:
    """쓰기 문들의 이름과 그 꼴 선언이 한 모듈에서 함께 나온다."""
    for constant, spelled in _DOOR_NAMES.items():
        assert getattr(write_shapes, constant) == spelled

    for name in _SHAPE_NAMES:
        shape = getattr(write_shapes, name)
        assert isinstance(shape, RequestShape)
    # 본문을 받는 세 문의 꼴은 저장소의 본문 상한으로 지어진다.
    drafted = write_shapes.draft_text_shapes(900)
    texts = (drafted.create_draft, drafted.modify_and_commit_draft, drafted.modify_and_commit_draft_as_verdict)

    # 각 꼴은 제가 서는 문의 이름을 스스로 안다 — 표와 선언이 어긋나지 않는다.
    assert {
        getattr(write_shapes, name).surface() for name in _SHAPE_NAMES
    } | {shape.surface() for shape in texts} == set(_DOOR_NAMES.values())


def test_the_environment_table_holds_every_env_name() -> None:
    """env 표는 이 모듈이 선언한 env 이름 **전량**이다.

    표를 손으로 적는 자리라, 이름을 하나 더하고 표에 안 실으면 그 결손이 도움말에서 조용히 빠진다. 필수 env는
    없다 — 검색 주소는 env가 아니라 search_settings.json에 선다.
    """
    declared = {
        value
        for name, value in vars(server_environment).items()
        if name.startswith("ENV_")
    }
    optional = {name for name, _ in server_environment.OPTIONAL_ENVIRONMENT}
    assert optional == declared
    assert not hasattr(server_environment, "REQUIRED_ENVIRONMENT")


def test_the_console_entry_still_answers_from_the_server_module() -> None:
    """``lncontextservice.surface.mcp_server:main`` — pyproject의 콘솔 스크립트."""
    assert callable(main)
    assert main.__module__ == "lncontextservice.surface.mcp_server"
