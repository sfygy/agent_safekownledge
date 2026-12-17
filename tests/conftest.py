"""Keep unit tests deterministic and offline by default.

L2 defaults to disabled in ``app.config``, and this file also pins both L2
switches to ``false`` so a developer's local ``.env`` cannot turn live L2
planning on during unrelated unit tests. The L2 suites opt in explicitly
through patched environment variables or injected settings.
"""

from __future__ import annotations

import os

os.environ["L2_PLANNER_ENABLED"] = "false"
os.environ["L2_EXECUTOR_ENABLED"] = "false"

# Importing app.main opens the task store during collection.
os.environ["A2A_STORE_BACKEND"] = "sqlite"
os.environ["A2A_OPENGAUSS_SCHEMA"] = ""
