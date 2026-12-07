# Dependencies of Robust Transfer: scipy and robust_laplacian.
# The installer puts them into the deps folder next to this file. Users have them there, so the path stays.
# The panel reads DEPENDENCIES_AVAILABLE at draw time.

import importlib
import os
import subprocess
import sys
import warnings
from dataclasses import dataclass

from bpy.types import Context, Operator

from ...common import OpResult

DEPS_PATH = os.path.join(os.path.dirname(__file__), "deps")
_PACKAGES = ("scipy", "robust_laplacian")
# A scipy build for another numpy fails with ValueError, AttributeError or RuntimeError, not only ImportError.
IMPORT_FAILURES = (ImportError, ValueError, AttributeError, RuntimeError)


def _drop_orphan_submodules(package: str) -> None:
    # When another addon fails to import its own scipy, submodules like scipy._lib stay loaded.
    # Our scipy then reuses them from the wrong folder and fails with "extension modules cannot be imported".
    if package not in sys.modules:
        for name in [name for name in sys.modules if name.startswith(package + ".")]:
            del sys.modules[name]


def _load() -> dict[str, str]:
    """Import each dependency. Return {module name: error text} for each one that fails."""
    if os.path.exists(DEPS_PATH):
        # Our deps must come first, because other addons put their own scipy builds on sys.path.
        if DEPS_PATH in sys.path:
            sys.path.remove(DEPS_PATH)
        sys.path.insert(0, DEPS_PATH)
    if os.path.exists(os.path.join(DEPS_PATH, "robust_laplacian-1.1.0.dist-info")):
        return {"robust_laplacian": "version 1.1.0 crashes Blender. Reinstall Dependencies"}
    # robust_laplacian can import scipy itself, so all orphans must go before the first import.
    for package in _PACKAGES:
        _drop_orphan_submodules(package)
    errors: dict[str, str] = {}
    for package in _PACKAGES:
        try:
            importlib.import_module(package)
        except IMPORT_FAILURES as error:
            cause = error.__cause__ or error.__context__
            errors[package] = f"{error}" + (f" ({cause})" if cause else "")
            # The panel shows only the start of the error and points the user to the system console.
            warnings.warn(f"Robust Transfer: cannot import {package}: {errors[package]}", stacklevel=1)
    return errors


_IMPORT_ERRORS = _load()
DEPENDENCIES_AVAILABLE: bool = not _IMPORT_ERRORS
# The import check runs once when the addon loads, so new dependencies need a restart.
_installed_this_session = False


def get_import_errors() -> dict[str, str]:
    return dict(_IMPORT_ERRORS)


@dataclass(frozen=True)
class Ready:
    pass


@dataclass(frozen=True)
class Missing:
    names: tuple[str, ...]


@dataclass(frozen=True)
class RestartNeeded:
    pass


@dataclass(frozen=True)
class LoadFailed:
    errors: tuple[tuple[str, str], ...]


DepsState = Ready | Missing | RestartNeeded | LoadFailed


def deps_state() -> DepsState:
    if DEPENDENCIES_AVAILABLE:
        return Ready()
    if not all(os.path.isdir(os.path.join(DEPS_PATH, package)) for package in _PACKAGES):
        return Missing(tuple(_IMPORT_ERRORS))
    # Files that were on disk at load time and still failed need a fix, so a restart does not help.
    return RestartNeeded() if _installed_this_session else LoadFailed(tuple(_IMPORT_ERRORS.items()))


class MESH_OT_install_robust_dependencies(Operator):
    """Install dependencies for Robust Shape Key Transfer"""

    bl_idname = "mesh.install_robust_dependencies"
    bl_label = "Install Robust Transfer Dependencies"
    bl_options = {"REGISTER"}

    def execute(self, context: Context) -> OpResult:
        global _installed_this_session
        os.makedirs(DEPS_PATH, exist_ok=True)
        self.report({"INFO"}, "Installing dependencies... This may take 30-60 seconds")
        # robust-laplacian 1.1.0 crashes Blender, so the version stays at 1.0.0.
        packages = ("scipy", "robust-laplacian==1.0.0")
        for package in packages:
            self.report({"INFO"}, f"Installing {package}...")
            # Without --upgrade, pip keeps a package that is in the folder, so a reinstall does nothing.
            command = [sys.executable, "-m", "pip", "install", "--target", DEPS_PATH, "--upgrade"]
            try:
                subprocess.check_call([*command, "--no-deps", package])
            except (subprocess.CalledProcessError, OSError) as error:
                self.report({"ERROR"}, f"Installation failed: {error}")
                manual = f'"{sys.executable}" -m pip install --target "{DEPS_PATH}" {" ".join(packages)}'
                self.report({"ERROR"}, f"Try manual install: {manual}")
                return {"CANCELLED"}
        _installed_this_session = True
        self.report({"INFO"}, "Dependencies installed successfully!")
        restart = "Please disable/re-enable addon (or F3 → Reload Scripts) to use Robust Transfer"
        self.report({"INFO"}, restart)
        return {"FINISHED"}
