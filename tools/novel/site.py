"""Assemble the GitHub Pages artifact from an explicit public file list."""
from pathlib import Path
import argparse
import hashlib
import shutil
import tempfile
import zipfile

from preview_runtime import COMPILER_FILES, PUBLIC_FILES

NOVEL = Path(__file__).resolve().parent
STUDIO = NOVEL.parent / "studio"
STUDIO_FILES = (
    ".nojekyll", "index.html", "studio.css", "studio.js", "folder-save.js", "inspector.js",
    "ui.js", "demo/studio.json", "pkg/studio_web.js", "pkg/studio_web_bg.wasm",
)
NOVEL_FILES = ("index.html", "novel.css", "novel.js", "graph.js", "pkg/novel_web.js",
               "pkg/novel_web_bg.wasm", *PUBLIC_FILES)


def verify(site):
    expected = set(STUDIO_FILES) | {f"novel/{name}" for name in NOVEL_FILES}
    directories = {parent.as_posix() for name in expected for parent in Path(name).parents}
    directories.discard(".")
    files = set()
    folders = set()
    for path in site.rglob("*"):
        name = path.relative_to(site).as_posix()
        if path.is_symlink():
            raise ValueError(f"Unexpected symbolic link in Pages artifact: {name}")
        (folders if path.is_dir() else files).add(name)
    if files != expected or folders != directories:
        raise ValueError(f"Unexpected Pages artifact contents: {sorted((files ^ expected) | (folders ^ directories))}")
    with zipfile.ZipFile(site / "novel/yonaki/compiler.zip") as compiler:
        if tuple(compiler.namelist()) != COMPILER_FILES:
            raise ValueError("Unexpected files inside the Yonaki browser compiler archive")
    if (site / "demo/studio.json").read_bytes() != (STUDIO / "fixtures/demo/studio.json").read_bytes():
        raise ValueError("Studio demo differs from the Studio fixture")


def assemble(site):
    if site.exists():
        raise ValueError(f"Pages output already exists: {site}")
    site.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=site.parent) as directory:
        staged = Path(directory) / "site"
        staged.mkdir()
        for root, names, target in [(STUDIO, STUDIO_FILES, staged), (NOVEL, NOVEL_FILES, staged / "novel")]:
            for name in names:
                source = root / "_site" / name
                dest = target / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
        verify(staged)
        staged.rename(site)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("--checksums", action="store_true")
    args = parser.parse_args()
    if args.checksums:
        verify(args.site)
        for path in sorted(args.site.rglob("*")):
            if path.is_file() and path.name != ".nojekyll":
                print(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(args.site).as_posix()}")
    else:
        assemble(args.site)
