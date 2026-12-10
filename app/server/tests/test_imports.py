import importlib
import sys

import lineapp


def test_importing_the_app_leaves_sys_path_alone():
    before = list(sys.path)
    importlib.reload(lineapp)
    assert sys.path == before
