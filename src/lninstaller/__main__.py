"""``python3 -m lninstaller`` 의 자리 — 엔트리는 :mod:`.cli` 가 쥔다."""

from lninstaller.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
