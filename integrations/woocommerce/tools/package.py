from pathlib import Path
import hashlib
import zipfile

root = Path(__file__).resolve().parents[1]
slug = "sentinelpay-woocommerce"
files = ["sentinelpay-woocommerce.php", "includes/gateway.php", "includes/blocks.php", "includes/protocol.php", "includes/service.php", "assets/blocks.js", "readme.txt"]
dist = root / "dist"
dist.mkdir(exist_ok=True)
target = dist / (slug + ".zip")
with zipfile.ZipFile(target, "w") as archive:
    for name in sorted(files):
        info = zipfile.ZipInfo(slug + "/" + name, date_time=(2026, 12, 2, 0, 0, 0))
        info.create_system = 3
        info.external_attr = 0o100644 << 16
        archive.writestr(info, (root / slug / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
with zipfile.ZipFile(target) as archive:
    assert archive.testzip() is None
    assert sorted(archive.namelist()) == sorted(slug + "/" + name for name in files)
    for name in files:
        assert archive.read(slug + "/" + name) == (root / slug / name).read_bytes()
digest = hashlib.sha256(target.read_bytes()).hexdigest()
(dist / (slug + ".sha256")).write_text(digest + "  " + target.name + "\n", encoding="ascii")
print(target.name, digest)
