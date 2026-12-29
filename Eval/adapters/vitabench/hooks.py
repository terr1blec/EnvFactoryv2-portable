from pathlib import Path

from lib.import_patch import PatchedImports


def install(source):
    PatchedImports(source, Path(__file__).with_name("hpc4.patch"), "src/").install()
