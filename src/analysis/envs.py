"""Read names, descriptions and public tool docs without importing environments."""

import ast
import json
from pathlib import Path
import re


REFERENCE = Path(__file__).with_name("benchmark_environments.json")


def text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def tool_description(doc: str) -> str:
    """Keep the public operation description; parameters stay in the source docs."""
    return text(re.split(r"\n\s*(?:Args|Arguments|Parameters|Returns|Raises|Examples?)\s*:", doc or "")[0])


def embedding_text(row: dict) -> str:
    """Use the same fields for ToolAgent and the benchmark reference."""
    names = list(dict.fromkeys(filter(None, [row["name"], row.get("key")])))
    parts = ["Name: " + " / ".join(names), "Description: " + text(row["description"])]
    parts.append("Public tools:")
    for tool in sorted(row["tools"], key=lambda item: item["name"]):
        description = tool_description(tool.get("description", ""))
        parts.append(tool["name"] + (": " + description if description else ""))
    return "\n".join(parts)


def public_tools(path: Path, sketch: dict) -> tuple[list[dict], str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    sketch_tools = {item["name"]: item for item in sketch.get("tools", [])}
    tools = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorators = [dec.func if isinstance(dec, ast.Call) else dec for dec in node.decorator_list]
        if not any((isinstance(dec, ast.Name) and dec.id == "tool")
                   or (isinstance(dec, ast.Attribute) and dec.attr == "tool") for dec in decorators):
            continue
        doc = ast.get_docstring(node) or ""
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call):
                for keyword in dec.keywords:
                    if keyword.arg == "description" and isinstance(keyword.value, ast.Constant):
                        doc = str(keyword.value.value)
        fallback = sketch_tools.get(node.name, {})
        tools.append({"name": node.name,
                      "description": tool_description(doc or fallback.get("description") or fallback.get("goal", "")),
                      "signature": ast.unparse(node.args), "line": node.lineno})
    class_doc = next((ast.get_docstring(node) for node in tree.body
                      if isinstance(node, ast.ClassDef) and node.name == path.stem), "")
    return sorted(tools, key=lambda item: item["name"]), ast.get_docstring(tree) or class_doc or ""


def collect_environments(root: Path, registry: Path, ecosystems: Path,
                         reference: Path | None = REFERENCE) -> tuple[list[dict], dict]:
    bindings = json.loads(registry.read_text(encoding="utf-8"))
    groups = json.loads(ecosystems.read_text(encoding="utf-8"))
    rows, reference_info = [], {}
    if reference is not None:
        catalog = json.loads(reference.read_text(encoding="utf-8"))
        rows.extend(catalog["environments"])
        reference_info = catalog["metadata"]
    for key, config in sorted(bindings.items()):
        path = root / config["path"]
        sketch_path = root / "envs" / "sketches" / f"{key}.json"
        sketch = json.loads(sketch_path.read_text(encoding="utf-8")) if sketch_path.exists() else {}
        tools, module_doc = public_tools(path, sketch)
        if not tools:
            raise ValueError(f"Registered environment {key} has no public @tool methods: {path}")
        name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key).replace("_", " ")
        rows.append({"id": "ToolAgent:" + key, "key": key, "source": "ToolAgent", "name": name,
                     "name_zh": "", "description": text(sketch.get("description") or module_doc),
                     "tools": tools, "groups": [name for name, group in sorted(groups.items())
                                                if key in group["environments"]],
                     "source_files": [config["path"]], "source_urls": [],
                     "evidence_note": "Current registered Python implementation and Sketch."})
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Environment IDs must be unique across the reference and registry.")
    for row in rows:
        row["embedding_text"] = embedding_text(row)
    return sorted(rows, key=lambda row: row["id"]), reference_info
