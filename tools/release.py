"""Build the local eql distribution from reviewed source files. Never publishes."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(".agents/skills/eql")
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
DIST = ROOT / "dist"


def sources():
    # Keep project data and unreviewed working files outside every distribution.
    manifest = ROOT / "tools/release-files.txt"
    for line in manifest.read_text().splitlines():
        path = Path(line)
        if (
            path.is_absolute()
            or ".." in path.parts
            or {".eql", ".discovery"}.intersection(path.parts)
        ):
            raise ValueError(f"invalid release path {path}")
        if any((ROOT / p).is_symlink() for p in (path, *path.parents)):
            raise ValueError(f"linked release input {path}")
        if not (ROOT / path).is_file():
            raise ValueError(f"missing release input {path}")
        yield path


def archive(source, paths, target, prefix):
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as output:
        for path in paths:
            output.write(source / path, prefix / path)


def main():
    paths = list(sources())
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "source"
        output = Path(folder) / "output"
        output.mkdir()
        for path in paths:
            dest = source / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, dest)
            dest.chmod(0o755 if path == Path("eql") else 0o644)
            # Stable ZIP metadata for repeated local builds of identical inputs.
            os.utime(dest, (946684800, 946684800))
        archive(source, paths, output / f"eql-{VERSION}.zip", Path(f"eql-{VERSION}"))
        skill_files = [p.relative_to(SKILL) for p in paths if p.is_relative_to(SKILL)]
        shutil.copy2(source / "LICENSE", source / SKILL / "LICENSE")
        archive(
            source / SKILL,
            [*skill_files, Path("LICENSE")],
            output / f"eql-skill-{VERSION}.zip",
            Path(SKILL.name),
        )
        subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", str(output)],
            cwd=source,
            env={**os.environ, "SOURCE_DATE_EPOCH": "946684800"},
            check=True,
        )
        (wheel,) = output.glob("*.whl")
        with zipfile.ZipFile(wheel) as package:
            if package.read(f"eql_cli-{VERSION}.dist-info/licenses/LICENSE") != (source / "LICENSE").read_bytes():
                raise ValueError("wheel license mismatch")
            for path in skill_files:
                if package.read(f"eql_cli/{path}") != (source / SKILL / path).read_bytes():
                    raise ValueError(f"wheel content mismatch for {path}")
        artifacts = sorted([*output.glob("*.zip"), wheel])
        sums = []
        for package in artifacts:
            with package.open("rb") as stream:
                sums.append(
                    f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {package.name}\n"
                )
        (output / "SHA256SUMS").write_text("".join(sums))
        DIST.mkdir(exist_ok=True)
        if DIST.is_symlink():
            raise ValueError("dist must be a local folder")
        for package in [*artifacts, output / "SHA256SUMS"]:
            dest = DIST / package.name
            if dest.is_symlink() or (
                dest.exists() and (not dest.is_file() or dest.stat().st_nlink != 1)
            ):
                raise ValueError(f"invalid destination {dest}")
            shutil.copyfile(package, dest)
        print(f"Built local artifacts in {DIST}")


if __name__ == "__main__":
    main()
