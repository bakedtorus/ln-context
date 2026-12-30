"""lexical_index — retrieve의 낱말 후보와 임베더가 없을 때의 받침을 지는 BM25 색인.

낱말 규칙은 설계의 bigram이다. 낱말은 제품 축어 규칙과 같은 영숫자·한글 덩어리이고, 한글 덩어리는 글자 2-gram으로
나누며, 영숫자 덩어리는 두 글자 이상만 소문자로 둔다. 점수는 Okapi BM25(k1 1.2, b 0.75, Lucene IDF)이고, N·df·평균
길이는 부를 때 준 모집단(허용 번호) 안에서 다시 센다. 색인은 프로세스 메모리에만 있고 디스크에 쓰지 않는다 — 처음 쓰일 때
검색 가능 현행 전량으로 세우고, 항목 색인기의 편입·철거·화해가 같은 번호로 고친다.

:func:`applies_to` 는 retrieve가 낱말 후보를 섞을지의 글자 규칙이다: 한글이 있거나, 글자가 든 영숫자 낱말이
하나 이상이고 그 모두가 식별자 꼴(밑줄, 글자에 붙은 숫자, 소문자 뒤 대문자)이면 참이다.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from typing import AbstractSet, Dict, List, Mapping, Optional, Tuple

from lncontext.verbatim.verbatim_query import _SHORTEST, _WORD

logger = logging.getLogger(__name__)

K1 = 1.2
B = 0.75
_HANGUL = re.compile(r"[가-힣]")
_LETTER = re.compile(r"[A-Za-z]")
_IDENTIFIER_SHAPE = re.compile(r"_|[A-Za-z][0-9]|[0-9][A-Za-z]|[a-z][A-Z]")


def tokens(text: str) -> List[str]:
    """글의 낱말 — 한글 덩어리는 글자 2-gram, 영숫자 덩어리는 두 글자 이상만 소문자로."""
    out: List[str] = []
    for token in _WORD.findall(text):
        if _HANGUL.match(token):
            out.extend(token[i:i + 2] for i in range(len(token) - 1))
        elif len(token) >= _SHORTEST:
            out.append(token.lower())
    return out


def applies_to(query: str) -> bool:
    """retrieve가 BM25 후보를 섞을지 — 한글이 있거나, 물음 전체가 식별자 꼴 낱말이면 참."""
    if _HANGUL.search(query):
        return True
    words = [token for token in _WORD.findall(query) if _LETTER.search(token)]
    return bool(words) and all(_IDENTIFIER_SHAPE.search(token) for token in words)


class LexicalIndex:
    """번호마다 «요지\\n본문»의 낱말 posting을 쥐는 메모리 색인 — 스레드 하나가 고치고 여럿이 읽는다(잠금 하나)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lengths: Dict[int, int] = {}
        self._postings: Dict[str, Dict[int, int]] = {}
        self._terms_of: Dict[int, Tuple[str, ...]] = {}

    def __len__(self) -> int:
        return len(self._lengths)

    def admit(self, item_no: int, gist: str, body: str) -> None:
        """번호의 글을 (다시) 넣는다 — 같은 번호의 옛 글은 먼저 걷는다."""
        text = f"{gist}\n{body}" if gist else body
        found = tokens(text)
        counts: Dict[str, int] = {}
        for token in found:
            counts[token] = counts.get(token, 0) + 1
        with self._lock:
            self._retract_locked(item_no)
            if not found:
                return
            self._lengths[item_no] = len(found)
            self._terms_of[item_no] = tuple(counts)
            for token, count in counts.items():
                self._postings.setdefault(token, {})[item_no] = count

    def admit_all(self, rows: Mapping[int, Tuple[str, str]]) -> None:
        for item_no, (gist, body) in rows.items():
            self.admit(item_no, gist, body)

    def retract(self, item_no: int) -> None:
        with self._lock:
            self._retract_locked(item_no)

    def _retract_locked(self, item_no: int) -> None:
        for token in self._terms_of.pop(item_no, ()):
            posting = self._postings.get(token)
            if posting is not None:
                posting.pop(item_no, None)
                if not posting:
                    del self._postings[token]
        self._lengths.pop(item_no, None)

    def top(self, query: str, allowed: Optional[AbstractSet[int]], k: int) -> List[Tuple[int, float]]:
        """허용 번호 안의 BM25 상위 k — 점수 0보다 큰 것만, 같으면 번호 순. 질의 낱말은 한 번씩 센다."""
        terms = list(dict.fromkeys(tokens(query)))
        if not terms or k <= 0:
            return []
        with self._lock:
            population = [no for no in self._lengths if allowed is None or no in allowed]
            alive = len(population)
            if alive == 0:
                return []
            average = sum(self._lengths[no] for no in population) / alive or 1.0
            scores: Dict[int, float] = {}
            for term in terms:
                posting = self._postings.get(term)
                if not posting:
                    continue
                inside = {no: tf for no, tf in posting.items() if allowed is None or no in allowed}
                df = len(inside)
                if df == 0:
                    continue
                idf = math.log(1.0 + (alive - df + 0.5) / (df + 0.5))
                for no, tf in inside.items():
                    norm = K1 * (1.0 - B + B * self._lengths[no] / average)
                    scores[no] = scores.get(no, 0.0) + idf * tf * (K1 + 1.0) / (tf + norm)
        ordered = sorted((no for no, score in scores.items() if score > 0), key=lambda no: (-scores[no], no))
        return [(no, scores[no]) for no in ordered[:k]]


__all__ = ["B", "K1", "LexicalIndex", "applies_to", "tokens"]
