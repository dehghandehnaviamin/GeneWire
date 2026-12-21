"""In-tree PEP 517 backend: maturin plus the packaged native executables.

maturin 1.16 packages one Cargo target per wheel for this project: the PyO3
extension. Two more native executables ship in the package directory: the
supervised decoder ``genewire-bam-filter`` from ``crates/genewire-bam`` and
the RFC 0009 native fetch entry point ``genewire-fetch`` from
``crates/genewire-fetch``, which runs that decoder as its sibling. Before
maturin writes a regular or editable wheel, this backend compiles each in its
own Cargo invocation (the decoder exactly as before), from the same source
tree, with the locked dependency graph and maturin's forwarded arguments, and
places them in the package directory.
``[tool.maturin] include`` then adds them to the wheel. Source distributions
carry source only; a wheel built from one compiles them again. The product
build never enables the ``fault-injection`` feature.

Every other hook is maturin's own.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Mapping

import maturin
from maturin import (  # noqa: F401 - re-exported PEP 517 hooks
    build_sdist,
    get_requires_for_build_editable,
    get_requires_for_build_sdist,
    get_requires_for_build_wheel,
    prepare_metadata_for_build_editable,
    prepare_metadata_for_build_wheel,
)

FILTER = "genewire-bam-filter"
FETCH = "genewire-fetch"
# Each executable is built by its own Cargo invocation, from its own crate.
# One invocation for both would unify dependency features across them and
# change the decoder's bytes relative to a standalone `cargo build` of
# genewire-bam, which the qualified decoder and its studies rely on.
EXECUTABLES = ((FILTER, "crates/genewire-bam/Cargo.toml"), (FETCH, "crates/genewire-fetch/Cargo.toml"))
# Forwarded from maturin's own build arguments so both Cargo invocations agree.
_FLAGS = ("--offline", "--frozen")
_VALUES = ("--target-dir", "--target")


def _cargo_arguments(config_settings: Mapping[str, Any] | None) -> list[str]:
    forwarded = []
    arguments = iter(maturin.get_maturin_pep517_args(config_settings))
    for argument in arguments:
        name = argument.split("=", 1)[0]
        if argument in _FLAGS:
            forwarded.append(argument)
        elif name in _VALUES:
            forwarded.append(argument if "=" in argument else f"{argument}={next(arguments, '')}")
    return forwarded


def _build_executable(name: str, manifest: str, config_settings: Mapping[str, Any] | None) -> None:
    root = Path.cwd()
    command = ["cargo", "build", "--release", "--locked", "--manifest-path", str(root / manifest),
               "--bin", name, "--message-format", "json-render-diagnostics", *_cargo_arguments(config_settings)]
    print("Running `{}`".format(" ".join(command)), file=sys.stderr, flush=True)
    result = subprocess.run(command, cwd=root, stdout=subprocess.PIPE, check=False)
    if result.returncode:
        raise RuntimeError(f"{name} build failed with exit status {result.returncode}")
    executables = set()
    for line in result.stdout.splitlines():
        message = json.loads(line)
        if (message.get("reason") == "compiler-artifact" and message.get("executable")
                and message["target"]["name"] == name):
            executables.add(message["executable"])
    if len(executables) != 1:
        raise RuntimeError(f"Cargo did not report exactly one {name} executable")
    destination = root / "python/genewire" / name
    staged = destination.with_name(f".{name}.partial")
    shutil.copyfile(executables.pop(), staged)
    os.chmod(staged, 0o755)
    os.replace(staged, destination)


def _build_executables(config_settings: Mapping[str, Any] | None) -> None:
    for name, manifest in EXECUTABLES:
        _build_executable(name, manifest, config_settings)


def build_wheel(wheel_directory: str, config_settings: Mapping[str, Any] | None = None,
                metadata_directory: str | None = None) -> str:
    _build_executables(config_settings)
    return maturin.build_wheel(wheel_directory, config_settings, metadata_directory)


def build_editable(wheel_directory: str, config_settings: Mapping[str, Any] | None = None,
                   metadata_directory: str | None = None) -> str:
    _build_executables(config_settings)
    return maturin.build_editable(wheel_directory, config_settings, metadata_directory)
