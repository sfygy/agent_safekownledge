"""Keep unit tests deterministic and offline by default.

The application uses L2 as the default knowledge route, which means
``load_settings()`` can hand the real Planner a question during a test. The
L2 suites opt in explicitly through patched environment variables or injected
settings; every other test runs the L1 path unless it says otherwise.
"""

from __future__ import annotations

import os

os.environ["L2_PLANNER_ENABLED"] = "false"
os.environ["L2_EXECUTOR_ENABLED"] = "false"
