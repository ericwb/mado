# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import os


def _get_version():
    """Return mado's version, which follows the git release tags."""
    # pylint: disable=import-outside-toplevel
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.path.exists(os.path.join(root, ".git")):
        # Running from a git checkout: ask git so the version is current
        try:
            import setuptools_scm

            return setuptools_scm.get_version(root=root)
        except Exception:  # pylint: disable=broad-except
            pass
    try:
        # Written by setuptools_scm when the package is built or installed
        from mado._version import version

        return version
    except ImportError:
        pass
    try:
        from importlib import metadata

        return metadata.version("Mado")
    except Exception:  # pylint: disable=broad-except
        return "0+unknown"


__version__ = _get_version()
