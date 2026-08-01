"""Text and structured output parsing utilities."""

import json
import re

# A whole string that is one Markdown code fence: ```lang\n ... \n``` (closing fence optional)
_FENCE_BLOCK_RE = re.compile(r"^```[a-zA-Z0-9_+.-]*[^\S\n]*\n(.*?)\n?```$", re.DOTALL)
_FENCE_OPEN_RE = re.compile(r"^```[a-zA-Z0-9_+.-]*[^\S\n]*\n?")


def strip_code_fences(text: str) -> str:
    """Unwrap a value that is wholly enclosed in a Markdown code fence.

    Handles ```` ```json\n{...}\n``` ````, ```` ```python\ncode\n``` ````, and the
    bare ```` ```\n...\n``` ```` form, tolerating a missing closing fence. Only a fence
    that wraps the ENTIRE (stripped) string is removed — content that merely mentions a
    fence somewhere inside is returned unchanged, so prose is never mangled.
    """
    if not isinstance(text, str):
        return text
    stripped = text.strip()
    match = _FENCE_BLOCK_RE.match(stripped)
    if match:
        return match.group(1).strip()
    # Opening fence only (closing forgotten): drop the opening fence line and any stray trailing fence.
    if stripped.startswith("```"):
        body = _FENCE_OPEN_RE.sub("", stripped)
        return re.sub(r"\n?```$", "", body).strip()
    return text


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


def parse_structured_output(text: str) -> dict:
    """Parse a string of XML-like tags."""
    OPEN_TAG = r'<([a-zA-Z_][a-zA-Z0-9_-]*)\s*>'
    CLOSE_TAG = r'</([a-zA-Z_][a-zA-Z0-9_-]*)\s*>'

    result: dict = {}
    text = text.strip()

    # Repair a missing closing tag at the END: "<a>..." -> "<a>...</a>"
    open_matches = list(re.finditer(OPEN_TAG, text))
    if open_matches:
        last_open = open_matches[-1]
        tag = last_open.group(1)
        if f"</{tag}>" not in text[last_open.end():]:
            text += f"</{tag}>"

    # Repair a missing opening tag at the START: "...</a>" -> "<a>...</a>"
    close_matches = list(re.finditer(CLOSE_TAG, text))
    if close_matches:
        first_close = close_matches[0]
        tag = first_close.group(1)
        if f"<{tag}>" not in text[:first_close.start()]:
            text = f"<{tag}>" + text

    # Extract every properly closed <tag>...</tag> pair
    pattern = r'(?s)<([a-zA-Z_][a-zA-Z0-9_-]*)>(.*?)</\1>'
    for tag, content in re.findall(pattern, text):
        content = strip_code_fences(content.strip())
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

    return result
