"""Text and structured output parsing utilities."""

import json
import re


def to_JSON(text: str, force_return_dict: bool = False) -> dict:
    """Convert text to JSON, extracting from markdown blocks if needed."""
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
    """Parse a string with XML-like tags and extract key-content pairs.

    Returns dict with:
    - think: reasoning content (from <think> tags)
    - non_think: non-reasoning content
    - other_keys: parsed XML-like tags from non_think content
    """
    result: dict = {}
    non_think_text = text.strip()

    # Extract reasoning content
    delimiter = '</think>'
    idx = text.find(delimiter)
    if idx != -1:
        result["think"] = text[:idx].strip()
        non_think_text = text[idx + len(delimiter):].strip()

    result["non_think"] = non_think_text

    # Handle last unclosed tags
    pattern = r'<([a-zA-Z_][a-zA-Z0-9_-]*)\s*>[^<]*$'
    matches = re.findall(pattern, non_think_text)
    if matches:
        last_unclosed_tag = matches[-1]
        if f"</{last_unclosed_tag}>" not in non_think_text:
            non_think_text += f"</{last_unclosed_tag}>"

    # Handle properly closed tags
    pattern = r'(?s)<([a-zA-Z_][a-zA-Z0-9_-]*)>(.*?)</\1>'
    matches = re.findall(pattern, non_think_text)

    for tag, content in matches:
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
