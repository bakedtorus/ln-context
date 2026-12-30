"""Git returns UTF-8 paths even when Windows Python uses a legacy code page."""
import json
import os
import subprocess
import sys
from pathlib import Path


def test_native_git_discovery_under_non_utf8_python(tmp_path):
    root = tmp_path / "한글 저장소"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    code = (
        "import json,sys; from pathlib import Path; "
        "from lnportableio.git_checkout import main_checkout_of; "
        "r=main_checkout_of(Path(sys.argv[1])); "
        "print(json.dumps({'kind':r.kind,'path':str(r.main_checkout)}))"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8=0", "-c", code, str(root)],
        env=env, capture_output=True, encoding="utf-8", timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not result.stderr
    assert json.loads(result.stdout) == {"kind": "found", "path": str(root.resolve())}
