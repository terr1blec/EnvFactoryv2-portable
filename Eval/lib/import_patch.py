"""Compile reviewed unified diff hunks during import, without touching source or bytecode."""
import importlib.abc
import importlib.util
import re
import sys
from pathlib import Path


def patches(path):
    result = {}
    lines = path.read_text().splitlines(keepends=True)
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("+++ b/"):
            filename = line[6:].strip()
            hunks = result.setdefault(filename, [])
        elif line.startswith("@@ "):
            match = re.match(r"@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@", line)
            start, count = int(match[1]) - 1, int(match[2] or 1)
            old, new = [], []
            i += 1
            while i < len(lines) and lines[i][:1] in (" ", "-", "+"):
                if lines[i][0] != "+":
                    old.append(lines[i][1:])
                if lines[i][0] != "-":
                    new.append(lines[i][1:])
                i += 1
            if len(old) != count:
                raise ValueError(f"Malformed hunk in {filename}")
            hunks.append((start, old, new))
            continue
        i += 1
    return result


def transform(source, hunks, filename):
    lines = source.splitlines(keepends=True)
    for start, old, new in reversed(hunks):
        if lines[start:start + len(old)] != old:
            raise ImportError(f"Reviewed hunk does not match {filename} at line {start + 1}")
        lines[start:start + len(old)] = new
    return "".join(lines)


class PatchedImports(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, root, patch, prefix=""):
        self.modules = {}
        for relative, hunks in patches(patch).items():
            module = Path(relative.removeprefix(prefix)).with_suffix("")
            key = ".".join(module.parts).removesuffix(".__init__")
            self.modules[key] = (root / relative, hunks)

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self.modules:
            file, _ = self.modules[fullname]
            return importlib.util.spec_from_file_location(fullname, file, loader=self,
                submodule_search_locations=[str(file.parent)] if file.name == "__init__.py" else None)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        path, hunks = self.modules[module.__name__]
        exec(compile(transform(path.read_text(), hunks, path), str(path), "exec"), module.__dict__)

    def install(self):
        loaded = self.modules.keys() & sys.modules.keys()
        if loaded:
            raise RuntimeError(f"Adapter must run before imports: {sorted(loaded)}")
        sys.meta_path.insert(0, self)
