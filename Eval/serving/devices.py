"""Validate the process-visible physical devices before vLLM claims HBM."""
import ctypes
import json
from pathlib import Path
import sys


def main(mode, devices):
    lib = ctypes.CDLL("libascendcl.so")
    count = ctypes.c_uint32()
    if lib.aclrtGetDeviceCount(ctypes.byref(count)):
        raise RuntimeError("CANN could not enumerate the allocation")

    def physical(fn):
        out = []
        for i in range(count.value):
            value = ctypes.c_int32()
            if fn(i, ctypes.byref(value)):
                raise RuntimeError("CANN device mapping failed")
            out.append(value.value)
        return out

    path = Path("service-devices.json")
    mapping = physical(lib.aclrtGetPhyDevIdByLogicDevId)
    if mode == "before":
        path.write_text(json.dumps([mapping[i] for i in devices]))
    else:
        expected = json.loads(path.read_text())
        if mapping != expected:
            getter = getattr(lib, "aclrtGetPhyDevIdByUserDevId", None)
            if not getter or physical(getter) != expected:
                raise RuntimeError("Process-visible devices differ from the requested allocation chips")


if __name__ == "__main__":
    main(sys.argv[1], list(map(int, sys.argv[2].split(","))))
