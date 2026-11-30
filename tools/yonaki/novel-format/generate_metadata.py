"""Generate the editor's character metadata, or export an optional local audio catalog."""
import argparse
import ast
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import font


def character_metadata():
    # Read the name grid constants without importing the image/audio build dependencies.
    tree = ast.parse((HERE.parent / "build.py").read_text())
    constants = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {"NAME_PAGES", "NAME_KANJI"}
    }
    f = font.Font()
    glyphs = set(chr(ch) for ch in f.a if 0x20 <= ch < 0x80)
    glyphs.update(font.CUSTOM)
    glyphs.update("　")
    for code in f.k:
        try:
            ch = (b"\x1b$B" + code.to_bytes(2, "big") + b"\x1b(B").decode("iso2022_jp")
            if f.has(ch):
                glyphs.add(ch)
        except UnicodeError:
            pass
    grid = set("".join(constants["NAME_PAGES"]) + constants["NAME_KANJI"]) & glyphs
    grid.discard("　")  # Empty cells cannot be typed.
    return {"glyphs": "".join(sorted(glyphs)), "grid": "".join(sorted(grid))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", action="store_true", help="print a local novel-assets.json catalog")
    parser.add_argument("--check", action="store_true", help="verify the checked-in character metadata")
    args = parser.parse_args()
    if args.audio:
        import build
        audio = build.load_audio(build.sc.Diag())
        print(json.dumps({key: sorted(audio[field])
                          for key, field in [("bgm", "songs"), ("se", "sfx"), ("amb", "amb")]}))
        return
    metadata = json.dumps(character_metadata(), ensure_ascii=False, indent=2) + "\n"
    path = HERE / "characters.json"
    if args.check:
        if path.read_text(encoding="utf-8") != metadata:
            parser.exit(1, "Yonaki editor character metadata needs regeneration\n")
    else:
        path.write_text(metadata, encoding="utf-8")


if __name__ == "__main__":
    main()
