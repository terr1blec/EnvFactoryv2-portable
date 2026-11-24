"""Human-readable tool capabilities for planning and grading, not API registration."""

import json
from typing import Any, Dict, List


def render_tools(tools: List[Dict[str, Any]], mode: str = "json") -> str:
    if mode == "json":
        return "\n".join(json.dumps(tool, ensure_ascii=False) for tool in tools)
    if mode == "compact":
        lines = []
        for tool in tools:
            fn = tool.get("function", tool)
            schema = fn.get("parameters") or {}
            properties = schema.get("properties") or {}
            required = set(schema.get("required") or [])
            parameters = []
            for key, spec in properties.items():
                spec = spec or {}
                ptype = spec.get("type", "any")
                ptype = "|".join(map(str, ptype)) if isinstance(ptype, list) else str(ptype)
                suffix = "" if key in required else "?"
                enum = spec.get("enum")
                if enum:
                    ptype = "|".join(map(str, enum))
                parameters.append(f"{key}{suffix}: {ptype}")
            signature = ", ".join(parameters)
            description = " ".join((fn.get("description") or "").split())
            line = f"- {fn.get('name', '')}({signature})"
            lines.append(f"{line}: {description}" if description else line)
        return "\n".join(lines)
    if mode == "md" or mode == "markdown":
        blocks = []
        for tool in tools:
            fn = tool.get("function", tool)
            schema = fn.get("parameters") or {}
            properties = schema.get("properties") or {}
            required = set(schema.get("required") or [])
            lines = [f"## {fn.get('name', '')}", (fn.get("description") or "").strip()]
            for key, spec in properties.items():
                spec = spec or {}
                ptype = spec.get("type", "any")
                ptype = "|".join(map(str, ptype)) if isinstance(ptype, list) else str(ptype)
                head = f"- {key} ({ptype}{', required' if key in required else ''})"
                desc = " ".join((spec.get("description") or "").split())
                if desc:
                    head += f": {desc}"
                if spec.get("enum"):
                    head += f" [one of: {', '.join(map(str, spec['enum']))}]"
                lines.append(head)
            if not properties:
                lines.append("- (no parameters)")
            blocks.append("\n".join(line for line in lines if line))
        return "\n\n".join(blocks)
    raise NotImplementedError(
        f"Unsupported mode '{mode}' for render_tools. Use 'json', 'compact', or 'md'."
    )
