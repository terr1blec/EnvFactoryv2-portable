"""Text and structured output parsing utilities."""

import json
import re
from datetime import datetime, timezone
from typing import Optional

# A whole string that is one Markdown code fence: ```lang\n ... \n``` (closing fence optional)
_FENCE_BLOCK_RE = re.compile(r"^```[a-zA-Z0-9_+.-]*[^\S\n]*\n(.*?)\n?```$", re.DOTALL)
_FENCE_OPEN_RE = re.compile(r"^```[a-zA-Z0-9_+.-]*[^\S\n]*\n?")


def strip_code_fences(text: str) -> str:
    """Unwrap a value that is wholly enclosed in a Markdown code fence."""
    if not isinstance(text, str):
        return text
    stripped = text.strip()
    match = _FENCE_BLOCK_RE.match(stripped)
    if match:
        return match.group(1).strip()
    if stripped.startswith("```"):
        body = _FENCE_OPEN_RE.sub("", stripped)
        return re.sub(r"\n?```$", "", body).strip()
    return text


def parse_iso_time(text) -> Optional[str]:
    """Normalize an ISO 8601 timestamp, or None when it cannot be parsed."""
    try:
        return datetime.fromisoformat(str(text).strip().replace("Z", "+00:00")).isoformat()
    except (TypeError, ValueError):
        return None


def utc_time(text) -> Optional[str]:
    """An ISO 8601 timestamp as UTC `...Z` (naive counts as UTC), or None when it cannot be parsed."""
    try:
        value = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="seconds") + "Z"


def truncate(text: str, max_len: int) -> str:
    """Truncate overly long text around a middle marker."""
    if len(text) <= max_len:
        return text
    marker = " ... (truncated) ... "
    budget = max_len - len(marker) - 1
    if budget < 2:
        return text[:max(max_len - 1, 0)]
    head = (budget + 1) // 2
    tail = budget - head
    return text[:head] + marker + text[len(text) - tail:]


def json_error_context(text: str, error: json.JSONDecodeError, width: int = 160) -> str:
    """Quote the text around a JSON syntax error so a model can locate it."""
    start = max(0, error.pos - width)
    return f"...{text[start:error.pos]}<<HERE>>{text[error.pos:error.pos + 40]}..."


def json_object(value):
    """JSON text of an object as a dict; anything else, including other JSON, is returned unchanged."""
    if not isinstance(value, str):
        return value
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        return value
    return decoded if isinstance(decoded, dict) else value


_JSON_TAILS = ("}", "]}", "}]}", "}}")


def loads_lenient(text: str):
    """json.loads that also accepts raw line breaks in strings, a comma lost at a line break, and lost closers.

    A failure raises the error of the original text, so its context quotes what the model wrote.
    """
    original, repaired = None, text
    for _ in range(64):
        try:
            return json.loads(repaired, strict=False)
        except json.JSONDecodeError as exc:
            original = original or exc
            if exc.msg != "Expecting ',' delimiter":
                break
            head = repaired[:exc.pos].rstrip()
            if not repaired[exc.pos:].strip(): # The text ended inside an open object or list
                for tail in _JSON_TAILS:
                    try:
                        return json.loads(head + tail, strict=False)
                    except json.JSONDecodeError:
                        continue
                break
            if "\n" not in repaired[len(head):exc.pos]: # Only a line break marks where a comma was lost
                break
            repaired = head + "," + repaired[len(head):]
    raise original


def to_bool(text) -> bool:
    if isinstance(text, bool):
        return text
    elif isinstance(text, str):
        return text.strip().lower() == "true"
    elif isinstance(text, list):
        return to_bool(text[-1] if text else False)
    else:
        return False


def to_JSON(text, force_return_dict: bool = False) -> dict:
    """Convert text to JSON, extracting from markdown blocks if needed."""
    # Return if already JSON
    if isinstance(text, (dict, list)):
        return text

    # Try direct JSON parse
    try:
        return json.loads(text)
    except Exception:
        pass

    # Extract outermost JSON object
    try:
        start = text.find('{')
        end = text.rfind('}')
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start:end + 1])
    except Exception:
        pass

    # Extract outermost list
    try:
        start = text.find('[')
        end = text.rfind(']')
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start:end + 1])
    except Exception:
        pass

    if force_return_dict:
        return {}
    return text


# HTML tag names that are never wrapper tags in our schemas
_HTML_TAG_NAMES = frozenset({
    "p", "div", "span", "br", "a", "li", "ul", "ol", "table", "thead", "tbody", "tr", "td", "th",
    "b", "i", "u", "em", "strong", "code", "pre", "h1", "h2", "h3", "h4", "h5", "h6",
    "img", "script", "style", "html", "body", "head", "form", "input", "button", "label",
})
_ACTION_FIELDS = frozenset({"op", "env", "path", "value"})


def _is_action_object(value: object) -> bool:
    return isinstance(value, dict) and set(value) == _ACTION_FIELDS


def _recover_omitted_xml_wrappers(result: dict, text: str) -> dict:
    """Fill <schema>/<actions> when the model emitted bare JSON instead of tags."""
    if "schema" in result and "actions" in result:
        return result
    fallback = to_JSON(strip_code_fences(text or ""))
    if "actions" not in result:
        if isinstance(fallback, list) and fallback and all(
            _is_action_object(item) for item in fallback
        ):
            result["actions"] = fallback
        elif _is_action_object(fallback):
            result["actions"] = [fallback]
    if (
        "schema" not in result
        and isinstance(fallback, dict)
        and fallback
        and not _is_action_object(fallback)
    ):
        result["schema"] = fallback
    return result


def parse_structured_output(text: str) -> dict:
    """Parse a string of XML-like tags."""
    OPEN_TAG = r'<([a-zA-Z_][a-zA-Z0-9_-]*)\s*>'
    CLOSE_TAG = r'</([a-zA-Z_][a-zA-Z0-9_-]*)\s*>'

    result: dict = {}
    text = text.strip()

    # Repair a misspelled closing tag: "<a>...</b>" -> "<a>...</a>" when </b> closes nothing
    open_matches = [m for m in re.finditer(OPEN_TAG, text) if m.group(1).lower() not in _HTML_TAG_NAMES]
    if open_matches:
        last_open = open_matches[-1]
        tag = last_open.group(1)
        if f"</{tag}>" not in text[last_open.end():]:
            orphans = [
                m for m in re.finditer(CLOSE_TAG, text[last_open.end():])
                if m.group(1).lower() not in _HTML_TAG_NAMES
                and f"<{m.group(1)}>" not in text[:last_open.end() + m.start()]
            ]
            if len(orphans) == 1:
                start = last_open.end() + orphans[0].start()
                text = text[:start] + f"</{tag}>" + text[last_open.end() + orphans[0].end():]

    # Repair a missing closing tag at the END: "<a>..." -> "<a>...</a>"
    open_matches = [m for m in re.finditer(OPEN_TAG, text) if m.group(1).lower() not in _HTML_TAG_NAMES]
    if open_matches:
        last_open = open_matches[-1]
        tag = last_open.group(1)
        if f"</{tag}>" not in text[last_open.end():]:
            text += f"</{tag}>"

    # Repair a missing opening tag at the START: "...</a>" -> "<a>...</a>"
    close_matches = [m for m in re.finditer(CLOSE_TAG, text) if m.group(1).lower() not in _HTML_TAG_NAMES]
    if close_matches:
        first_close = close_matches[0]
        tag = first_close.group(1)
        if f"<{tag}>" not in text[:first_close.start()]:
            text = f"<{tag}>" + text

    # Extract every properly closed <tag>...</tag> pair
    pattern = r'(?s)<([a-zA-Z_][a-zA-Z0-9_-]*)>(.*?)</\1>'
    for tag, content in re.findall(pattern, text):
        # A prose mention of the tag before the real block opens the match early
        content = strip_code_fences(content.rsplit(f"<{tag}>", 1)[-1].strip())
        try:
            parsed_content = json.loads(content)
        except json.JSONDecodeError:
            parsed_content = content

        if tag in result:
            if isinstance(result[tag], list):
                result[tag].append(parsed_content)
            else:
                result[tag] = [result[tag], parsed_content]
        else:
            result[tag] = parsed_content

    return _recover_omitted_xml_wrappers(result, text)
