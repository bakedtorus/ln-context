"""The Hermes directory plugin shim.

Hermes imports ``$HERMES_HOME/plugins/<name>/`` as a package and calls its top-level ``register``. A checkout of this
repository is that directory, so this file puts ``src`` (found from its own place) on ``sys.path`` and hands over
:func:`lnhermes.register`. Nothing else imports this file: tests, type checks and the MCP server use ``src/`` directly.
"""

import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")

if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from lnhermes import register  # noqa: E402,F401  (the loader reads this attribute)

__all__ = ["register"]
