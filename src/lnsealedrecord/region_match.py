"""RegionMatch — one recall search hit.

A region the vector search matched, carrying what a consumer needs to serve it
*honestly*: recall is a memory of a **specific past point**, so a
match reports its capture time and whether the source has since gone stale — the
consumer labels, it never silently drops (★가 serve-with-label, not exclude).

State is private; consumers read the conceptual facts through behaviour
(``path`` / ``captured_at`` / ``score`` / ``is_stale``), never the internals —
the same rich-object idiom as :class:`~ln_context.topics.matched_message`.
"""

from __future__ import annotations


class RegionMatch:
    """A recall hit: which region, how relevant, as-of when, still fresh?"""

    def __init__(
        self,
        path: str,
        region: str,
        content_hash: str,
        captured_at: float,
        score: float,
        is_stale: bool,
        below_floor: bool = False,
    ) -> None:
        self._path = path
        self._region = region
        self._content_hash = content_hash
        self._captured_at = captured_at
        self._score = score
        self._is_stale = is_stale
        self._below_floor = below_floor

    def path(self) -> str:
        """The file path this hit points to (the minimap pointer)."""
        return self._path

    def region(self) -> str:
        """맞은 **대목의 자리**(제목 계보 라벨·없으면 빈 문자열).

        ★소환의 답은 판정이 아니라 **입구**라, 어느 절인지까지 짚어야 받는
        쪽이 열어 보고 스스로 판단한다(트리거의 조건 = 도달성). 파일 하나가
        벡터 하나이던 때는 실을 것이 없어 빈 문자열이었다.
        """
        return self._region

    def content_hash(self) -> str:
        """The captured content's hash — resolve key into the disk seam."""
        return self._content_hash

    def captured_at(self) -> float:
        """When this memory was captured = the past-point label."""
        return self._captured_at

    def score(self) -> float:
        """Cosine similarity to the query (higher = closer)."""
        return self._score

    def is_stale(self) -> bool:
        """True when the source was superseded since capture (serve + flag)."""
        return self._is_stale

    def is_below_floor(self) -> bool:
        """★답에는 있으나 **문턱은 못 넘은** 줄인가.

        폭의 *최소 보장*이 실어 준 줄이다 — 문턱만이면 점수 스케일이 낮은
        질의가 0개가 되어 도달이 죽으므로 넣지만, **넣었다는 사실을 숨기면**
        조용한 폴백이 된다. ★가와 같은 계열: 빼지 않고 **라벨한다**.
        """
        return self._below_floor
