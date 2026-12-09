# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
import os

import pytest

import mado

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_version_is_set():
    assert isinstance(mado.__version__, str)
    assert mado.__version__ and mado.__version__ != "0+unknown"


@pytest.mark.skipif(
    not os.path.exists(os.path.join(ROOT, ".git")), reason="not a git checkout"
)
def test_version_follows_git():
    setuptools_scm = pytest.importorskip("setuptools_scm")
    assert mado.__version__ == setuptools_scm.get_version(root=ROOT)
