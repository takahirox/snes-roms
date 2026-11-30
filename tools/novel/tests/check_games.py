"""Check the exported Yonaki scenario with the game compiler in a temporary tree."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]


def run(*args, cwd=None):
    subprocess.run(args, cwd=cwd, check=True)


def compare_text_layout(cli, work):
    sys.path.insert(0, str(ROOT / "tools/yonaki"))
    import font
    import script

    source = work / "layout.txt"
    trace = work / "layout-trace.json"
    # Exercise half-width characters, punctuation push-out, multipage wrapping
    # and replacement widths that differ from the script's default names.
    paragraph = ("航と千尋は「ABCを見た!?」と書いた。窓には雨が流れている……。" * 6)
    source.write_text(f"*start\n{paragraph}\n@title\n", encoding="utf-8")
    normalized = script.name_vars(script.normalize(paragraph, font.Font()))
    for names in [("航", "千尋"), ("あいうえ", "花"), ("花", "さくらこ")]:
        lengths = tuple(map(len, names))
        pages = script.pages(script.wrap(normalized, lens=lengths))
        trace.write_text(json.dumps({"names": names, "actions": [{"action": "next"}] * (len(pages) - 1)}))
        frames = json.loads(subprocess.check_output([cli, "preview", source, "--trace", trace]))
        expected = [[(line.replace("\x03", names[0]).replace("\x04", names[1]), script.width(line, lengths))
                     for line in page] for page in pages]
        assert [[(row["text"], row["width"]) for row in frame["rows"]] for frame in frames] == expected
    print("Editor preview agrees with the Yonaki compiler on representative wrapping and name lengths.")


def verify(cli):
    with tempfile.TemporaryDirectory(prefix="novel-games-") as directory:
        work = Path(directory)
        source = ROOT / "data/yonaki"
        compare_text_layout(cli, work)
        archive = work / "scenario.zip"
        run(cli, "export", source, archive)
        exported = work / "exported"
        exported.mkdir()
        originals = [source / "endings.txt", *sorted((source / "scenario").glob("*.txt"))]
        with ZipFile(archive) as zipped:
            assert set(zipped.namelist()) == {p.relative_to(source).as_posix() for p in originals}
            for original in originals:
                relative = original.relative_to(source)
                contents = zipped.read(relative.as_posix())
                assert contents == original.read_bytes(), f"Round trip changed {relative}"
                path = exported / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(contents)
        with (work / "validation.json").open("wb") as report:
            subprocess.run([cli, "validate", archive], stdout=report, check=True)

        # Keep make and compiler outputs isolated. The only links are read-only build inputs.
        for name in ["assets", "data", "src"]:
            (work / name).symlink_to(ROOT / name, target_is_directory=True)
        shutil.copyfile(ROOT / "Makefile", work / "Makefile")
        tools = work / "tools"
        tools.mkdir()
        (tools / "vendor").symlink_to(ROOT / "tools/vendor", target_is_directory=True)
        shutil.copyfile(ROOT / "tools/png_codec.py", tools / "png_codec.py")
        for game in ["adv", "yonaki"]:
            target = tools / game
            target.mkdir()
            for tool in (ROOT / "tools" / game).glob("*.py"):
                shutil.copyfile(tool, target / tool.name)

        run("make", "-j2", "all", f"PYTHON={sys.executable}",
            f"YONAKI_FLAGS=--strict --scenario {exported / 'scenario'}", cwd=work)
        for game, rom in [("adv", "shionari.sfc"), ("yonaki", "yonaki.sfc")]:
            assert (work / "build" / game / rom).read_bytes() == (ROOT / "dist" / rom).read_bytes(), rom
        print(f"All {len(originals) - 1} Yonaki scripts and endings.txt round-tripped byte for byte.")
        print("The current compiler accepted the export in strict mode. Both ROMs match dist byte for byte.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 tools/novel/tests/check_games.py PATH_TO_SFC_NOVEL")
    if not (ROOT / "tools/vendor/cc65-2.19/bin/ca65").is_file():
        sys.exit("Run python3 tools/bootstrap.py from the repository root first.")
    verify(Path(sys.argv[1]).resolve())
