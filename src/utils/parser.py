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


def parse_bare_json(text: str, tag: str):
    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError as exc:
        # 有些 Grade 回答写完了最后一项，却漏了最外层的 ]}。所有判词仍由 rubric 校验。
        if tag == "grade" and exc.pos == len(text) and text.endswith("}"):
            try:
                closed = json.loads(text + "]}", strict=False)
            except json.JSONDecodeError:
                pass
            else:
                if isinstance(closed, dict) and closed.keys() == {"rubrics"} and isinstance(closed["rubrics"], list):
                    return closed
        raise


def parse_iso_time(text, *, require_timezone: bool = False) -> Optional[str]:
    """Normalize an ISO 8601 timestamp, optionally requiring an explicit UTC offset."""
    try:
        value = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
        if require_timezone and value.utcoffset() is None:
            return None
        return value.isoformat()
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


def loads_lenient(text: str, *, object_pairs_hook=None):
    """json.loads that also accepts raw line breaks in strings, a comma lost at a line break, and lost closers.

    A failure raises the error of the original text, so its context quotes what the model wrote.
    """
    original, repaired = None, text
    for _ in range(64):
        try:
            return json.loads(repaired, strict=False, object_pairs_hook=object_pairs_hook)
        except json.JSONDecodeError as exc:
            original = original or exc
            if exc.msg != "Expecting ',' delimiter":
                break
            head = repaired[:exc.pos].rstrip()
            if not repaired[exc.pos:].strip(): # The text ended inside an open object or list
                for tail in _JSON_TAILS:
                    try:
                        return json.loads(head + tail, strict=False, object_pairs_hook=object_pairs_hook)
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


_OPEN_TAG = re.compile(r'<([a-zA-Z_][a-zA-Z0-9_-]*)\s*>')
_CLOSE_TAG = re.compile(r'</([a-zA-Z_][a-zA-Z0-9_-]*)\s*>')


def _open_tags(text: str, start: int = 0):
    """Wrapper-tag openings from ``start``; HTML tags are content."""
    return (m for m in _OPEN_TAG.finditer(text, start) if m.group(1).lower() not in _HTML_TAG_NAMES)


def _json_body(text: str) -> bool:
    """A JSON object or array, also after the repairs loads_lenient makes."""
    body = strip_code_fences(text.strip())
    if body[:1] not in ("{", "["):
        return False
    try:
        return isinstance(loads_lenient(body), (dict, list))
    except ValueError:
        return False


def _close_open_blocks(text: str) -> str:
    """Close a JSON block left open before the next tag or the end; text inside complete blocks is never touched."""
    index = 0
    while match := next(_open_tags(text, index), None):
        tag, end = match.group(1), match.end()
        if (close := text.find(f"</{tag}>", end)) >= 0:
            index = close + len(tag) + 3
            continue
        cuts = [m.start() for m in _open_tags(text, end)] + [len(text)]
        cut = next((cut for cut in cuts if _json_body(text[end:cut])), None)
        if cut is None: # Prose after a tag mention stays prose
            index = end
            continue
        head = text[:cut].rstrip()
        text = head + f"</{tag}>" + text[cut:]
        index = len(head) + len(tag) + 3
    return text


def parse_structured_output(text: str, *, object_pairs_hook=None) -> dict:
    """Parse a string of XML-like tags."""
    result: dict = {}
    text = text.strip()

    # Repair a misspelled closing tag: "<a>...</b>" -> "<a>...</a>" when </b> closes nothing
    open_matches = list(_open_tags(text))
    if open_matches:
        last_open = open_matches[-1]
        tag = last_open.group(1)
        if f"</{tag}>" not in text[last_open.end():]:
            orphans = [
                m for m in _CLOSE_TAG.finditer(text, last_open.end())
                if m.group(1).lower() not in _HTML_TAG_NAMES
                and f"<{m.group(1)}>" not in text[:m.start()]
            ]
            if len(orphans) == 1:
                text = text[:orphans[0].start()] + f"</{tag}>" + text[orphans[0].end():]

    text = _close_open_blocks(text)

    # Repair a missing closing tag at the END: "<a>..." -> "<a>...</a>"
    open_matches = list(_open_tags(text))
    if open_matches:
        last_open = open_matches[-1]
        tag = last_open.group(1)
        if f"</{tag}>" not in text[last_open.end():]:
            text += f"</{tag}>"

    # Repair a missing opening tag at the START: "...</a>" -> "<a>...</a>"
    close_matches = [m for m in _CLOSE_TAG.finditer(text) if m.group(1).lower() not in _HTML_TAG_NAMES]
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
            parsed_content = json.loads(content, object_pairs_hook=object_pairs_hook)
        except json.JSONDecodeError:
            parsed_content = content

        if tag in result:
            if isinstance(result[tag], list):
                result[tag].append(parsed_content)
            else:
                result[tag] = [result[tag], parsed_content]
        else:
            result[tag] = parsed_content

    return result
