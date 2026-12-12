import os
import subprocess
import sys

import pytest

from conftest import ROOT

CORE = ["frame", "roi", "palette", "db", "importers", "exporters", "config", "version", "settings", "mailer"]


@pytest.mark.parametrize("module", CORE)
def test_core_module_does_not_import_qt(module):
    code = (f"import sys; import m256app.{module}; "
            "bad = [m for m in sys.modules if m.startswith(('PySide6', 'PyQt'))]; "
            "sys.exit(1 if bad else 0)")
    assert subprocess.run([sys.executable, "-c", code], check=False,
                          env={**os.environ, "PYTHONPATH": str(ROOT / "src")}).returncode == 0
