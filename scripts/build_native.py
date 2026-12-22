"""Build the C++ core and its Python module, then run the C++ unit tests.

    uv sync --group native
    uv run python scripts/build_native.py          # build into apex/sim/
    uv run python scripts/build_native.py --test   # also run the C++ tests (ctest)

Needs CMake 3.20+ and a C++17 compiler. The module lands next to ``apex/sim/lapsim.py`` as
``_apex_native.<abi>.so`` (git-ignored); ``apex.sim.native.available()`` reports whether it loaded.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="run the C++ unit tests after building")
    ap.add_argument("--build-dir", default=str(ROOT / "build" / "native"))
    ap.add_argument("--clean", action="store_true")
    a = ap.parse_args()
    try:
        import pybind11
    except ImportError:
        print("pybind11 is missing: run `uv sync --group native` first", file=sys.stderr)
        return 2
    if shutil.which("cmake") is None:
        print("cmake is not on PATH", file=sys.stderr)
        return 2
    build = Path(a.build_dir)
    if a.clean and build.exists():
        shutil.rmtree(build)
    cfg = [
        "cmake",
        "-S",
        str(ROOT / "cpp"),
        "-B",
        str(build),
        "-DCMAKE_BUILD_TYPE=Release",
        f"-Dpybind11_DIR={pybind11.get_cmake_dir()}",
        f"-DPython_EXECUTABLE={sys.executable}",
        f"-DAPEX_PY_OUT={ROOT / 'apex' / 'sim'}",
    ]
    subprocess.run(cfg, check=True)
    subprocess.run(["cmake", "--build", str(build), "--parallel"], check=True)
    if a.test:
        subprocess.run(["ctest", "--test-dir", str(build), "--output-on-failure"], check=True)
    print("built apex.sim._apex_native")
    return 0


if __name__ == "__main__":
    sys.exit(main())
