# SPDX-License-Identifier: BSD-2-Clause
"""Check archive rejection without a compiler, SDK or target execution."""
import importlib.util
from pathlib import Path
import tempfile

spec = importlib.util.spec_from_file_location("x11_build", Path(__file__).with_name("build.py"))
recipe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipe)
for package in (recipe.XCB, recipe.XCBPROTO):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        # Start at the affected input so no other source or compiler is needed.
        original = recipe.PINS
        recipe.PINS = {package: original[package]}
        for content in (None, b"corrupt archive"):
            if content is not None:
                (root / (package + ".tar.xz")).write_bytes(content)
            try:
                recipe.stage_sources(root, root / "work", root / "stage")
            except ValueError as failure:
                assert "missing or mismatched input" in str(failure)
                assert not (root / "work").exists()
                assert not (root / "stage").exists()
            else:
                raise AssertionError("bad source accepted")
        recipe.PINS = original
print("4 XCB source refusal checks passed")
