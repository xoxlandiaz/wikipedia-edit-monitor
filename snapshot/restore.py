"""Rebuild the collected database from the committed parts and check it against SHA256SUMS.

    python3 snapshot/restore.py [--out data/snapshot/wikimon.sqlite]
    python3 snapshot/restore.py --source snapshot/live --name live.sqlite      # to data/snapshot/live.sqlite

Standard library only. The result is the read-only snapshot; never run the collector on it.
"""
import argparse
import hashlib
import lzma
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHUNK = 1 << 20


def expected(sums, name):
    for line in sums.read_text(encoding="utf-8").splitlines():
        digest, _, file = line.partition("  ")
        if file == name:
            return digest
    raise SystemExit(f"{sums} has no entry for {name}")


def part_files(folder, name="wikimon.sqlite"):
    parts = sorted(folder.glob(f"{name}.xz.part-[0-9][0-9]"))
    if not parts or [p.name[-2:] for p in parts] != [f"{i:02d}" for i in range(len(parts))]:
        raise SystemExit(f"the snapshot parts in {folder} are missing or incomplete")
    return parts


def restore(folder, out, name="wikimon.sqlite"):
    """Check every part, decompress them in order, check the result, then move it into place."""
    sums, parts = folder / "SHA256SUMS", part_files(folder, name)
    listed = [line.partition("  ")[2] for line in sums.read_text(encoding="utf-8").splitlines()
              if line.partition("  ")[2].startswith(f"{name}.xz.part-")]
    if listed != [p.name for p in parts]:
        raise SystemExit("the parts do not match SHA256SUMS; check out the repository again")
    for part in parts:
        with part.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected(sums, part.name):
                raise SystemExit(f"{part.name} is damaged; check out the repository again")
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary, digest = out.with_name(out.name + ".partial"), hashlib.sha256()
    decompressor = lzma.LZMADecompressor()
    try:
        with temporary.open("wb") as target:
            for part in parts:
                with part.open("rb") as source:
                    while chunk := source.read(CHUNK):
                        data = decompressor.decompress(chunk)
                        digest.update(data)
                        target.write(data)
        if not decompressor.eof or digest.hexdigest() != expected(sums, name):
            raise SystemExit("the restored database does not match SHA256SUMS")
        os.replace(temporary, out)
    finally:
        temporary.unlink(missing_ok=True)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="default: data/snapshot/<name>")
    parser.add_argument("--source", type=Path, default=HERE, help="folder of the parts and SHA256SUMS")
    parser.add_argument("--name", default="wikimon.sqlite", help="file name listed in SHA256SUMS")
    args = parser.parse_args(argv)
    args.out = args.out or HERE.parent / "data" / "snapshot" / args.name
    if args.out.exists():
        raise SystemExit(f"{args.out} already exists; remove it or pass --out")
    print(restore(args.source, args.out, args.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
