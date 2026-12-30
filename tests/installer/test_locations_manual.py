"""매뉴얼의 자리는 배포 형태가 정한다 — 파일 존재를 더듬어 고르지 않는다.

과녁 넷: 1) 체크아웃·tarball 꼴이면 소스 뿌리의 부모다 2) 패키지 안 resources
디렉터리가 있으면 설치물이고 매뉴얼은 그 안이다 — 부모에 남의 README 가
있어도 고르지 않는다 3) 어느 꼴이든 파일 존재는 답을 바꾸지 않는다 4) wheel
빌드가 복사하는 자리와 이 모듈이 읽는 자리는 한 값이다.
"""

from __future__ import annotations

import ast
from pathlib import Path

from lninstallbase.locations import (
    INSTALLED_RESOURCES_RELATIVE,
    MANUAL_RELATIVE,
    PROJECT_DECLARATION_NAME,
    PROJECT_NAME,
    InstallerLocations,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _checkout(tmp_path: Path) -> InstallerLocations:
    (tmp_path / "저장소" / "src" / "lncontext").mkdir(parents=True)
    (tmp_path / "저장소" / PROJECT_DECLARATION_NAME).write_text(
        f'[project]\nname = "{PROJECT_NAME}"\n', encoding="utf-8"
    )
    return InstallerLocations(
        interpreter="/기계/bin/python3",
        source_root=str(tmp_path / "저장소" / "src"),
    )


def _installed(tmp_path: Path) -> InstallerLocations:
    site = tmp_path / "venv" / "lib" / "python3.13" / "site-packages"
    (site / INSTALLED_RESOURCES_RELATIVE).mkdir(parents=True)
    return InstallerLocations(
        interpreter="/기계/bin/python3", source_root=str(site)
    )


# ------------------------------------------------------------ 체크아웃 꼴


def test_a_checkout_answers_beside_its_source_root(tmp_path: Path) -> None:
    locations = _checkout(tmp_path)

    assert not locations.is_installed_distribution()
    assert locations.manual() == str(tmp_path / "저장소" / MANUAL_RELATIVE)


def test_a_checkout_answers_the_same_whether_the_file_exists(
    tmp_path: Path,
) -> None:
    """존재 검사는 여기 없다 — 비었는지는 소비자가 판정해 크게 말한다."""
    locations = _checkout(tmp_path)
    before = locations.manual()
    (tmp_path / "저장소" / MANUAL_RELATIVE).write_text("# 매뉴얼\n", encoding="utf-8")

    assert locations.manual() == before


# -------------------------------------------------------------- 설치물 꼴


def test_an_installed_distribution_answers_inside_its_package(
    tmp_path: Path,
) -> None:
    locations = _installed(tmp_path)
    resources = Path(locations.source_root) / INSTALLED_RESOURCES_RELATIVE

    assert locations.is_installed_distribution()
    assert locations.manual() == str(resources / MANUAL_RELATIVE)


def test_a_stranger_readme_beside_site_packages_is_never_chosen(
    tmp_path: Path,
) -> None:
    """부모의 관계없는 README 는 존재해도 답이 아니다."""
    locations = _installed(tmp_path)
    stranger = Path(locations.source_root).parent / MANUAL_RELATIVE
    stranger.write_text("# 남의 프로젝트\n", encoding="utf-8")

    assert locations.manual() != str(stranger)
    assert locations.manual().startswith(
        str(Path(locations.source_root) / INSTALLED_RESOURCES_RELATIVE)
    )


def test_a_broken_install_without_resources_is_still_not_a_checkout(
    tmp_path: Path,
) -> None:
    """resources 가 통째로 없어도 부모의 남의 README 는 답이 아니다."""
    site = tmp_path / "venv" / "lib" / "python3.13" / "site-packages"
    (site / "lncontext").mkdir(parents=True)  # 패키지는 있는데 resources 가 없다
    stranger = site.parent / MANUAL_RELATIVE
    stranger.write_text("# 남의 프로젝트\n", encoding="utf-8")
    locations = InstallerLocations(interpreter="/기계/bin/python3", source_root=str(site))

    assert locations.is_installed_distribution()
    assert locations.manual() != str(stranger)
    assert locations.manual() == str(site / INSTALLED_RESOURCES_RELATIVE / MANUAL_RELATIVE)


def test_a_src_directory_beside_someone_elses_pyproject_is_not_our_checkout(
    tmp_path: Path,
) -> None:
    root = tmp_path / "남의 프로젝트"
    (root / "src" / "lncontext").mkdir(parents=True)
    (root / PROJECT_DECLARATION_NAME).write_text('[project]\nname = "other"\n', encoding="utf-8")
    locations = InstallerLocations(interpreter="/기계/bin/python3", source_root=str(root / "src"))

    assert not locations.is_source_checkout()


def test_the_declaration_is_parsed_not_searched(tmp_path: Path) -> None:
    """작은따옴표 표기는 우리 것이고, 주석의 decoy 는 남의 것이다."""
    def locations_with(declaration: str) -> InstallerLocations:
        root = tmp_path / str(abs(hash(declaration)))
        (root / "src" / "lncontext").mkdir(parents=True)
        (root / PROJECT_DECLARATION_NAME).write_text(declaration, encoding="utf-8")
        return InstallerLocations(interpreter="/기계/bin/python3", source_root=str(root / "src"))

    assert locations_with("[project]\nname = 'ln-context'\n").is_source_checkout()
    assert not locations_with(
        '[project]\nname = "foreign"\n# example: name = "ln-context"\n'
    ).is_source_checkout()
    assert not locations_with('[tool.other]\nname = "ln-context"\n').is_source_checkout()
    assert not locations_with("this is not = toml = [\n").is_source_checkout()


def test_the_real_checkout_identifies_itself() -> None:
    assert InstallerLocations.from_runtime().is_source_checkout()


def test_an_installed_distribution_answers_even_when_the_manual_is_missing(
    tmp_path: Path,
) -> None:
    """설치물이 매뉴얼을 안 실었어도 자리는 그 안이다 — 체크아웃으로 강등하지 않는다."""
    locations = _installed(tmp_path)

    assert not Path(locations.manual()).exists()
    assert locations.manual().startswith(
        str(Path(locations.source_root) / INSTALLED_RESOURCES_RELATIVE)
    )


# ------------------------------------------------- 빌드와 읽기는 한 값이다


def test_the_wheel_build_copies_to_the_place_this_module_reads() -> None:
    """setup.py 는 패키지를 import 하지 않으므로 값을 한 번 더 적는다 — 그 둘이
    갈리면 설치물의 매뉴얼은 실리고도 안 읽힌다. 구문 트리로 값을 꺼내 대조한다."""
    tree = ast.parse((REPO_ROOT / "setup.py").read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in (
                "RESOURCES",
                "MANUALS",
            ):
                values[target.id] = eval(  # noqa: S307 — 우리 파일의 리터럴
                    compile(ast.Expression(node.value), "setup.py", "eval"),
                    {"Path": Path},
                )

    assert values["RESOURCES"] == INSTALLED_RESOURCES_RELATIVE
    assert set(values["MANUALS"]) == {str(MANUAL_RELATIVE)}
