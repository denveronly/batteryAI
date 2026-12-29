import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_the_version_is_known_as_built_without_build_version(tmp_path):
    """The files as the Dockerfile lays them out, with HEATING_VERSION=dev as in a build without the argument."""
    shutil.copytree(ROOT / "app", tmp_path / "app")
    shutil.copy(ROOT / "config.yaml", tmp_path / "app" / "addon_config.yaml")
    assert "COPY config.yaml /app/addon_config.yaml" in (ROOT / "Dockerfile").read_text()
    shown = subprocess.run([sys.executable, "-c", "import main; print(main.VERSION)"], cwd=tmp_path / "app", capture_output=True, text=True,
                           env={"HEATING_VERSION": "dev", "DATA_DIR": str(tmp_path)}, check=True).stdout.strip()
    assert shown == re.search(r'version: "(.+)"', (ROOT / "config.yaml").read_text())[1]
