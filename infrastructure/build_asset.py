"""Package Python-only Lambda dependencies with the app, including their license metadata."""

import shutil
import subprocess
import sys
from pathlib import Path


def build():
    root = Path(__file__).resolve().parents[1]
    asset = root / "infrastructure" / "cdk.out" / "lambda-package"
    # Build a fresh, isolated directory so removed handlers do not persist.
    import tempfile

    asset.parent.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="lambda-", dir=asset.parent))
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-compile",
            "--no-deps",
            "--target",
            str(dest),
            "standardwebhooks==1.0.0",
            "segno==1.6.6",
        ],
        check=True,
    )
    for source, target in (
        (root / "core", dest),
        (root / "dashboard", dest / "dashboard"),
    ):
        for module in source.rglob("*.py"):
            output = target / module.relative_to(source)
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(module, output)
    return str(dest)
