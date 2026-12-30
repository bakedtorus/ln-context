"""``python3 -m lncontextservice.installer`` — the service's part of the installation (:mod:`.entry`).

이 파일이 하는 일은 종료 코드를 프로세스에 옮기는 것뿐이다. 설치기는 콘솔 스크립트로 설치되기 **전에** 부르는
도구라 ``-m`` 이 유일한 부름 길이다.
"""

from __future__ import annotations

from lncontextservice.installer.entry import main

if __name__ == "__main__":
    raise SystemExit(main())
