"""색인 파일 하나를 **여러 프로세스**가 나눠 쓴다.

동작설계의 검증 둘이 여기 산다:

- **가시** — 다른 프로세스가 덧붙인 행이 이 프로세스의 **다음 질의**에서 보인다.
  색인이 프로세스 국소이던 시절에는 형제의 쓰기가 영영 안 보였고, 그 자리를
  커서가 메웠다. 이제는 구조가 그 일을 한다.
- **경합** — 두 프로세스가 동시에 판을 세우려 하면 **하나만 이긴다**. 진 쪽은
  이름 없는 제 임시 파일을 지우고 물러나므로 이긴 쪽의 중심 파일이 안 사라진다.

★스레드가 아니라 프로세스다: 계약의 절반(sqlite 파일 잠금·행 번호 발급·포인터)이
프로세스 경계에서만 시험된다. 반대편은 :mod:`index_child` 가 진다.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List

from index_stage import ClusteredVectors, numbers_of, open_index, plant

from lnsealedrecord.result_breadth import ResultBreadth

CHILD = Path(__file__).resolve().parent / "index_child.py"
CHILD_TIMEOUT = 120.0
BREADTH = ResultBreadth(cap=10)


def _run(*arguments: str) -> str:
    """하위 프로세스 하나 — stderr는 실패했을 때 문장으로 올린다."""
    finished = subprocess.run(
        [sys.executable, str(CHILD), *arguments],
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, encoding="utf-8"
    )
    assert finished.returncode == 0, finished.stderr
    return finished.stdout.strip()


def test_a_row_another_process_appended_shows_up_in_the_next_query(
    tmp_path: Path,
) -> None:
    """형제 프로세스의 편입이 이 프로세스의 다음 질의에서 보인다."""
    material = ClusteredVectors(dimension=32)
    index = open_index(tmp_path)
    plant(index, material, items=10, chunks_each=2)
    before = index.covered()
    query = material.scatter(1)
    assert max(numbers_of(index.search(query, BREADTH))) <= 10

    live = int(_run("admit", str(tmp_path), "101", "5", "32", "11"))

    assert live == (before + 5) * 2
    answer = index.search(query, BREADTH)
    assert index.covered() == before + 5
    assert set(numbers_of(answer)) & set(range(101, 106))


def test_only_one_of_two_processes_wins_the_plate(tmp_path: Path) -> None:
    """판 세우기의 CAS — 둘이 같은 번호를 노리면 하나만 커밋한다."""
    material = ClusteredVectors(dimension=32)
    index = open_index(tmp_path)
    plant(index, material, items=700, chunks_each=2)   # 1,400행 > 문턱
    gate = tmp_path / "go"

    runners = [
        subprocess.Popen(
            [sys.executable, str(CHILD), "train", str(tmp_path), str(gate)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, encoding="utf-8"
        )
        for _ in range(2)
    ]
    gate.write_text("go\n", encoding="utf-8")
    said: List[str] = []
    for runner in runners:
        out, err = runner.communicate(timeout=CHILD_TIMEOUT)
        assert runner.returncode == 0, err
        said.append(out.strip())

    assert sorted(said) == ["lost", "won"], said
    assert index.epoch_number() == 1
    # 이긴 쪽의 중심 파일이 남아 있어야 질의가 판을 읽는다(진 쪽이 지우면
    # 답이 조용히 전수로 내려간다).
    answer = index.search(material.scatter(1), BREADTH)
    assert len(answer) == 10
