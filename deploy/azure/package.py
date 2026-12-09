"""Create and validate a Linux App Service ZIP from a committed release and built frontend."""
import argparse
import io
from pathlib import Path, PurePosixPath
import stat
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = "frontend/dist/optivaryn"
VIDEO = "optivaryn-demo.mp4"
SOURCE = ("backend/app", "backend/scripts/download_model.py", "backend/requirements.txt",
          "deploy/azure/start.sh", "NOTICE", "licenses")
REQUIRED = {"backend/app/main.py", "backend/app/schema.sql", "backend/scripts/download_model.py",
            "backend/requirements.txt", "requirements.txt", "deploy/azure/start.sh", "NOTICE",
            "licenses/Apache-2.0.txt", f"{FRONTEND}/3rdpartylicenses.txt",
            f"{FRONTEND}/browser/index.html", f"{FRONTEND}/browser/{VIDEO}"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def validate(archive):
    names = set()
    folded = set()
    for info in archive.infolist():
        name = info.filename
        path = PurePosixPath(name)
        if (info.is_dir() or not name or path.is_absolute() or path.as_posix() != name
                or ".." in path.parts or "\\" in name or ":" in name
                or any(ord(c) < 32 for c in name)
                or name.casefold() in folded or stat.S_ISLNK(info.external_attr >> 16)):
            raise ValueError(f"Invalid or duplicate archive path: {name!r}")
        if not (name in {"requirements.txt", "NOTICE", "backend/requirements.txt",
                         "backend/scripts/download_model.py", "deploy/azure/start.sh",
                         f"{FRONTEND}/3rdpartylicenses.txt"}
                or name.startswith(("backend/app/", "licenses/", f"{FRONTEND}/browser/"))):
            raise ValueError(f"Unexpected deployment file: {name}")
        if name.endswith(".sh"):
            data = archive.read(info)
            if b"\r" in data or data.startswith(b"\xef\xbb\xbf"):
                raise ValueError(f"Shell script must use LF and no BOM: {name}")
        names.add(name)
        folded.add(name.casefold())
    if REQUIRED - names:
        raise ValueError(f"Missing required files: {sorted(REQUIRED - names)}")
    if archive.read("requirements.txt") != archive.read("backend/requirements.txt"):
        raise ValueError("Root requirements differ from backend requirements")
    if archive.testzip() is not None:
        raise ValueError("ZIP CRC validation failed")


def build(output):
    if git("status", "--porcelain", "--untracked-files=normal").strip():
        raise ValueError("Commit reviewed changes and use a clean working tree before packaging")
    output = output.resolve()
    if output.is_relative_to(ROOT):
        raise ValueError("Choose an output ZIP outside the repository")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ValueError("Output already exists; choose a new release ZIP filename")
    source = git("archive", "--format=zip", "HEAD", *SOURCE)
    created = False
    try:
        with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as target:
            created = True
            for info in original.infolist():
                if not info.is_dir():
                    if stat.S_ISLNK(info.external_attr >> 16):
                        raise ValueError(f"Symlink not permitted: {info.filename}")
                    target.writestr(info.filename, original.read(info))
            target.writestr("requirements.txt", original.read("backend/requirements.txt"))
            base = ROOT / FRONTEND
            browser = base / "browser"
            if not browser.is_dir() or browser.is_symlink():
                raise ValueError("Build the production Angular frontend first")
            if (browser / VIDEO).read_bytes() != git("show", f"HEAD:frontend/public/{VIDEO}"):
                raise ValueError("Built demo video differs from the committed original")
            for path in sorted(browser.rglob("*")):
                if path.is_symlink():
                    raise ValueError(f"Symlink not permitted: {path}")
                if path.is_file():
                    target.write(path, path.relative_to(ROOT).as_posix())
            license_file = base / "3rdpartylicenses.txt"
            if license_file.is_symlink():
                raise ValueError("Frontend licence file must not be a symlink")
            target.write(license_file, license_file.relative_to(ROOT).as_posix())
        with zipfile.ZipFile(output) as archive:
            validate(archive)
    except Exception:
        if created:
            output.unlink(missing_ok=True)
        raise
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        output = build(args.output)
    except (OSError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Package failed: {exc}\n")
    print(f"Verified Linux deployment package: {output}")


if __name__ == "__main__":
    main()
