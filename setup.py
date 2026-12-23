from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext as _build_ext

ROOT = Path(__file__).resolve().parent
BUILD_DIR = ROOT / "build"
INCLUDE_DIR = ROOT / "include"
STATICLIB_PATH = BUILD_DIR / "libblood_toml_core.a"
HEADER_PATH = INCLUDE_DIR / "blood_toml_core.h"


def find_blood_bin() -> str:
    env_bin = os.environ.get("BLOOD_BIN")
    if env_bin:
        return env_bin
    which_bin = shutil.which("blood")
    if which_bin:
        return which_bin
    home_bin = Path.home() / ".blood" / "bin" / "blood"
    if home_bin.is_file() and os.access(home_bin, os.X_OK):
        return str(home_bin)
    raise RuntimeError(
        "Could not locate the `blood` compiler. Set BLOOD_BIN or install Blood "
        "v0.0.19 into ~/.blood/bin/blood."
    )


def configure_env() -> dict[str, str]:
    env = os.environ.copy()
    if not env.get("BLOOD_CPU"):
        env.pop("BLOOD_CPU", None)
    if sys.platform == "darwin" and platform.machine() == "arm64":
        env.setdefault("MACOSX_DEPLOYMENT_TARGET", "15.0")
    return env


class BloodBuildExt(_build_ext):
    def run(self) -> None:
        self._build_blood_staticlib()
        super().run()

    def _build_blood_staticlib(self) -> None:
        blood_bin = find_blood_bin()
        BUILD_DIR.mkdir(parents=True, exist_ok=True)
        INCLUDE_DIR.mkdir(parents=True, exist_ok=True)
        env = configure_env()
        if (ROOT / "package.lock").is_file():
            fetch_cmd = [blood_bin, "pkg", "fetch"]
            print(f"Fetching Blood deps: {' '.join(fetch_cmd)}", flush=True)
            subprocess.run(fetch_cmd, cwd=str(ROOT), env=env, check=True)
        lto = os.environ.get("BLOOD_LTO") or ("thin" if sys.platform == "darwin" else "off")
        cmd = [
            blood_bin,
            "build",
            "blood_toml",
            "--release",
            f"--lto={lto}",
            "--emit",
            "staticlib",
            "--emit-header",
            str(HEADER_PATH),
            "-o",
            str(STATICLIB_PATH),
        ]
        print(f"Building Blood staticlib: {' '.join(cmd)}", flush=True)
        subprocess.run(cmd, cwd=str(ROOT), env=env, check=True)


def get_link_args() -> list[str]:
    if sys.platform.startswith("linux"):
        return ["-lm", "-lpthread"]
    return []


# Ensure MACOSX_DEPLOYMENT_TARGET is set for the C extension link step as well.
if sys.platform == "darwin" and platform.machine() == "arm64":
    os.environ.setdefault("MACOSX_DEPLOYMENT_TARGET", "15.0")

ext_modules = [
    Extension(
        name="blood_toml._blood_toml",
        sources=["csrc/blood_toml_py.c"],
        include_dirs=["include"],
        extra_objects=[str(STATICLIB_PATH)],
        extra_compile_args=["-O3", "-fPIC"],
        extra_link_args=get_link_args(),
    )
]

setup(
    ext_modules=ext_modules,
    cmdclass={"build_ext": BloodBuildExt},
)
