"""Read credentials without shell evaluation or value-bearing exceptions."""
import re
import shlex

from lib.paths import P


def env_file(path):
    data = {}
    for index, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip().removeprefix("export ").strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        try:
            if value.startswith(("'", '"')):
                fields = shlex.split(value, comments=True)
            else:
                fields = [re.split(r"\s+#", value, maxsplit=1)[0].rstrip()]
        except ValueError:
            fields = None
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or fields is None or len(fields) > 1:
            raise ValueError(f"Malformed {path.name} at line {index}") from None
        data[key] = fields[0] if fields else ""
    return data


def judge():
    env = env_file(P.secrets / "judge.env")
    keys = ("EVAL_LLM_MODEL", "EVAL_LLM_BASE_URL", "EVAL_LLM_API_KEY")
    if not all(env.get(key) for key in keys):
        raise ValueError("judge.env is missing a required field")
    return {k: env[k] for k in keys}


def vllm_key():
    value = (P.secrets / "vllm_api_key").read_text().strip()
    if not value or any(ch.isspace() for ch in value):
        raise ValueError("Invalid vllm_api_key file")
    return value
