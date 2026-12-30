"""the texts a reader of the exclusive create meets say what the design decided.

과녁: the caller's doc (``_write_redirect``), the primitive's module doc
(``lnportableio.exclusive_file``) and the package doc (``lnportableio``) each say that no signal is held off and that
the cut around the create is the accepted cost, and carry no deferral as current — in Korean or English.
"""

from __future__ import annotations

import lnportableio
from lncontextservice.installer.project_wiring import _write_redirect
from lnportableio import exclusive_file

_DEFERRAL_WORDS = ("미루기", "미룬", "deferred_signals", "signals_deferred", "deferral", "defers", "deferred signal")


def _deferral_words_in(text: str) -> list:
    lowered = text.lower()
    return [word for word in _DEFERRAL_WORDS if word.lower() in lowered]


def test_the_redirect_write_doc_says_no_signal_is_held_off() -> None:
    doc = _write_redirect.__doc__ or ""
    assert "신호는 막지 않는다" in doc and "SIGKILL" in doc, doc
    assert _deferral_words_in(doc) == [], doc


def test_the_exclusive_file_module_doc_says_no_signal_is_held_off() -> None:
    doc = exclusive_file.__doc__ or ""
    assert "No signal is held off" in doc, doc
    assert _deferral_words_in(doc) == [], doc


def test_the_package_doc_names_no_deferral_module() -> None:
    doc = lnportableio.__doc__ or ""
    assert _deferral_words_in(doc) == [], doc
