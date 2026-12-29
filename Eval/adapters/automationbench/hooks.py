from pathlib import Path

from lib.import_patch import PatchedImports


def install(source, v15=False):
    patch = Path(__file__).with_name("hpc4_v1_5.patch" if v15 else "hpc4.patch")
    PatchedImports(source, patch).install()
    return patch
