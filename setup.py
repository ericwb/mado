# Copyright © 2020 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import re

import setuptools


APP = ["main.py"]
DATA_FILES = []
OPTIONS = {
    "iconfile": os.path.join("icons", "mado.icns"),
    # cryptography loads its C bindings indirectly, so py2app misses them
    "includes": ["_cffi_backend"],
    "plist": {
        "CFBundleName": "Mado",
        "CFBundleIdentifier": "com.github.mado",
        "NSHumanReadableCopyright": "Copyright © 2020-2026 Eric Brown",
    },
}

# The version follows the git release tags (see pyproject.toml).  macOS
# wants a plain numeric version in the app bundle, so give py2app only the
# release part, e.g. 1.2.1 for 1.2.1.dev3+g1234abc.
try:
    from setuptools_scm import get_version

    _release = re.match(r"\d+(\.\d+)*", get_version()).group(0)
    OPTIONS["plist"].update(
        CFBundleShortVersionString=_release, CFBundleVersion=_release
    )
except (ImportError, LookupError, AttributeError):
    pass

setuptools.setup(
    name="Mado",
    app=APP,
    author="Eric Brown",
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    packages=setuptools.find_packages(),
    python_requires=">=3.12",
    setup_requires=[
        "cryptography",
        "py2app",
        "Pillow",
        "des",
        "setuptools_scm>=8",
    ],
)
