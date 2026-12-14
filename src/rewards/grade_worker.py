"""One bounded generated-grader invocation for threaded rollout reward callers."""

import json
import sys
from contextlib import redirect_stdout

from src.rewards.tool_reward_fcn import compute_tool_reward_fcn


if __name__ == "__main__":
    payload = json.load(sys.stdin)
    # A generated grader's prints must not corrupt the result protocol.
    with redirect_stdout(sys.stderr):
        result = compute_tool_reward_fcn(**payload)
    json.dump(result, sys.stdout)
