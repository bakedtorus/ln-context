"""Nothing private or internal stands in the public tree.

The gate reads every text file of ``src/``, ``tests/``, ``.github/`` and the repository root, and names each line that
holds a private network address, a person's path or account, the name of a package that is not published, or a
reference into a record store, a document or a directory the reader cannot open. File names are held to the same rule.

Record numbers in brackets are ordinary test data (``"node_nos": [...]``), so a bare one is a finding only where a
reader meets it as a reference: comments, docstrings, documents and the strings of the product. A number without
brackets is a finding there when it stands as a word of its own or carries a Korean particle; years, round quantities,
file modes, ``ISO 8601`` and numbers with a unit are not.

The forbidden words are put together from pieces, so this file passes its own gate.
"""

from __future__ import annotations

import ast
import io
import re
import subprocess
import tokenize
from pathlib import Path
from typing import Iterator, List, Mapping, Pattern, Tuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCANNED_DIRECTORIES = ("src", "tests", ".github")
SUFFIXES = {".py", ".md", ".txt", ".toml", ".yaml", ".yml", ".json", ".jsonl", ".cfg", ".ini", ".in", ".sh", ".cmd", ""}
SKIPPED_NAMES = {"__pycache__", ".DS_Store"}

_UNPUBLISHED = ("ln" "mux", "lncontext" "served", "lnsecure" "serving", "ln" "sker", "lnboot" "policy", "ergo" "nomics",
                "ato" "ll", "ln" "compressor", "lnsource" "vault", "ln" "processor")
_RECORD_WORDS = ("항" "목", "동작" "설계", "구조" "설계", "동" "작", "구" "조", "컨" "셉", "결" "정", "재검" "토",
                 "item", "items", "node", "nodes", "behaviour", "structure", "concept", "decision", "reflection")

_PARTICLES = ("의", "이", "가", "은", "는", "을", "를", "에", "에서", "에게", "로", "으로", "와", "과", "도", "만", "부터", "까지",
              "처럼", "대로")
# A number that is not a year, a round quantity, a file mode or the time format's name.
_RECORD_NUMBER = r"(?<![\w.,/:=#\[·~+*<>-])(?!0)(?!\d*00(?!\d))(?!8601(?!\d))\d{4,5}"
_YEAR = r"(?!(?:19|20)\d\d(?!\d))"

# Findings wherever they stand.
ANYWHERE: Mapping[str, Pattern[str]] = {
    "private address": re.compile(
        r"(?<![\d.])(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})"
        r"(?![\d.])"),
    "personal path or account": re.compile("ho" r"il[._]ryu|rei" "theta|hermes-" "workspace", re.IGNORECASE),
    "unpublished package": re.compile("|".join(_UNPUBLISHED), re.IGNORECASE),
    "form of address": re.compile("린" "님"),
    "record reference": re.compile(r"(?:^|[^\w])(?:" + "|".join(_RECORD_WORDS) + r") ?\[\d{2,5}\]", re.IGNORECASE),
    "internal document number": re.compile(r"P0\.\d+-|(?<![\w-])0\d{3}-0\d{2}(?![\w-])"),
    "host note code": re.compile(r"(?<![A-Za-z0-9])HA\d{4}(?!\d)"),
    "removed directory": re.compile(r"(?<![\w/])(?:cla" r"uses|pro" r"bes)/"),
}
# Findings only where a reader meets them as a reference.
IN_PROSE: Mapping[str, Pattern[str]] = {
    "bare record number": re.compile(r"(?<![\w\])])\[\d{4,5}\]"),
    "record number": re.compile(r"(?<![\w&])#\d{4,5}\b"),
    "record number with a particle": re.compile(
        _RECORD_NUMBER + "(?:" + "|".join(sorted(_PARTICLES, key=len, reverse=True)) + ")(?![가-힣])"),
    "record number as a word": re.compile(_RECORD_NUMBER.replace(r"(?!0)", r"(?!0)" + _YEAR)
                                          + r"(?=\s*[—;)]|'s\b|\s+[^\W\d_]|\s*$)"),
    "record number before a colon": re.compile(_RECORD_NUMBER.replace(r"(?!0)", r"(?!0)" + _YEAR) + r"\s?:(?![\d/])"),
    # A three-digit document number, alone or with its section; a permission mask is not one.
    "three-digit document number": re.compile(
        r"(?<!umask )(?<!mode )(?<![\w.,:/=+*<>-])0\d{2}(?!\d|[A-Za-z_]|[.,:%/-]\d)"),
    "numbered case": re.compile(r"^\s*(?:# ?)?[*-] \d{4,5}(?:·\d{4,5})*:"),
}


def _is_docstring(node: ast.AST) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _python_prose(source: str, with_strings: bool) -> Iterator[Tuple[int, str]]:
    """The comments and docstrings of a Python file, and its other strings when *with_strings*."""
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            yield token.start[0], token.string
    for node in ast.walk(ast.parse(source)):
        value = getattr(node, "value", None) if _is_docstring(node) else node if with_strings else None
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            for offset, line in enumerate(value.value.splitlines()):
                yield value.lineno + offset, line


def findings_in(name: str, source: str, *, product: bool = True) -> List[str]:
    """Each finding of one file as ``kind: line number: line``."""
    lines = list(enumerate(source.splitlines(), 1))
    if name.endswith(".py"):
        prose = list(_python_prose(source, with_strings=product))
    else:
        prose = [] if name.endswith((".json", ".jsonl")) and not product else lines
    found = {(number, kind, line.strip()[:160]) for number, line in lines
             for kind, pattern in ANYWHERE.items() if pattern.search(line)}
    found |= {(number, kind, line.strip()[:160]) for number, line in prose
              for kind, pattern in IN_PROSE.items() if pattern.search(line)}
    return [f"{kind}: {number}: {line}" for number, kind, line in sorted(found)]


def _files() -> List[Path]:
    under = [path for directory in SCANNED_DIRECTORIES for path in sorted((ROOT / directory).rglob("*"))]
    top = sorted(path for path in ROOT.iterdir() if path.is_file() and path.name != ".git")
    return [path for path in [*top, *under]
            if path.is_file() and path.suffix in SUFFIXES and not SKIPPED_NAMES & set(path.parts)
            and not any(part.endswith(".egg-info") for part in path.parts)
            and not path.name.endswith(".lock")]


def test_no_file_carries_a_private_or_internal_reference() -> None:
    files = _files()
    assert len(files) > 900, "the gate did not find the tree"
    found = []
    for path in files:
        relative = path.relative_to(ROOT).as_posix()
        product = not relative.startswith("tests/")
        found += [f"{relative}: {one}" for one in findings_in(path.name, path.read_text(encoding="utf-8"), product=product)]
    assert not found, f"{len(found)} findings:\n" + "\n".join(found[:80])


def test_the_projects_own_store_is_not_in_the_tree() -> None:
    """The store directory names a machine's server: Git tracks nothing of it, and an exported tree has none."""
    if (ROOT / ".git").exists():
        tracked = subprocess.run(["git", "ls-files", "--", ".ln_context"], cwd=ROOT, capture_output=True, text=True,
                                 encoding="utf-8", timeout=60)
        assert tracked.returncode == 0, tracked.stderr
        assert tracked.stdout.split() == [], "take it out of the index with git rm --cached"
    else:
        assert not (ROOT / ".ln_context" / "connection.json").exists()


def test_no_file_name_carries_one() -> None:
    names = [path.relative_to(ROOT).as_posix() for path in _files()]
    unpublished = ANYWHERE["unpublished package"]
    numbered = re.compile(r"(?:^|_)\d{4,5}(?:_|\.)")
    assert not [name for name in names if unpublished.search(name) or numbered.search(Path(name).name)]


@pytest.mark.parametrize("line", [
    "HOST = 'http://192." "168.0.12:8000'",
    "HOST = 'http://10." "1.2.3'",
    "PLACE = '/Users/ho" "il.ryu/project'",
    "import ln" "mux",
    "from lncontext" "served import door",
    "x = 1  # 항" "목 [77]",
    "x = 1  # see behaviour [" "1234]",
    "x = 1  # as before ([" "12345])",
    "x = 1  # decided in #" "12345",
    '"""린' '님 decided this."""',
    "SAID = 'stops ([" "9258])'",
    '"""Cases.\n\n* 1913' '0: the first\n"""',
    "x = 1  # 그 stage의 신고가 781" "7의 완료 신고인가",
    "x = 1  # 풀지 못하면 963" "3의 거절과 같다",
    '"""910' '5에서 정한 셋째 조건."""',
    "x = 1  # 783" "0과 7850의 끝나는 조건",
    '"""815' '4 — a move into a full parent is refused."""',
    "x = 1  # 633" "8's assertion fails here",
    "x = 1  # the wording 986" "7 removed",
    "x = 1  # --------- 1912" "9",
    "x = 1  # the default graph of ln" "processor",
    "x = 1  # found in P0" ".3-0003",
    '"""Birth (010' '7-002)."""',
    "x = 1  # what stood before 986" "7: the window",
    "x = 1  # as HA" "0003 measured",
    "SAID = 'HA" "0003'",
    "x = 1  # one thread owns it (00" "6 §5.2)",
    '"""The identity column (00' '6 §6)."""',
    "x = 1  # measured (`04" "7`)",
    "x = 1  # connections are thread-affine (00" "2): one thread",
    "WHERE = '(cla" "uses/lncontext/interface_text.py)'",
])
def test_a_planted_reference_is_found(line: str) -> None:
    assert findings_in("planted.py", line + "\n")


@pytest.mark.parametrize("line", [
    "VERSION = '10.0.19041'",
    "HOST = 'http://127.0.0.1:11434'",
    "HOST = 'http://203.0.113.5:8000'",
    "row = rows[1234]",
    "found = {'node_nos': [20886]}",
    "x = 1  # rows[1234] is the last one",
    "COLOUR = '#a1b2c3'",
    "x = 1  # ISO 8601은 시각의 꼴이고, 인자도 ISO 8601로 받는다",
    "x = 1  # 3000으로 올린 저장소에서 3001자가 거절된다",
    "x = 1  # 2048자에서 자른다",
    "x = 1  # 1970년 이전, Copyright 2026 BakedTorus",
    "x = 1  # mode 0600 on POSIX, WinError 1920",
    "x = 1  # within 4000 characters",
    "PORT = 11434",
    "WHERE = 'src/lncontext/interface_text.py'",
    "x = 1  # a limit of 3000: 2500 characters is one piece",
    "x = 1  # changed in 2026: the new form",
    "x = 1  # http://127.0.0.1:11434/api, at 12:34:56",
    "ELAPSED = f'{seconds * 1000:.0f} ms'",
    "TAIL = text[-3000:]",
    "x = 1  # signed with HMAC-SHA256, ALPHA0003",
    "x = 1  # section §5.2 of the page, 0.067 seconds, 1,006 rows",
    "x = 1  # umask 077, mode 022",
    "x = 1  # the clauses of a sentence, 2026-12-31",
])
def test_ordinary_text_is_not_a_finding(line: str) -> None:
    assert findings_in("ordinary.py", line + "\n") == []


def test_test_data_keeps_its_numbers_and_a_comment_beside_it_does_not() -> None:
    assert findings_in("test_data.py", "SHOWN = '[20876] a node'\n", product=False) == []
    assert findings_in("test_data.py", "SHOWN = ''  # [" "20876] a node\n", product=False)
