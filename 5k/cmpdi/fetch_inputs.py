"""Fetch checksum-pinned source PDFs, the CMPDI index and SOI font files."""

import argparse
import csv
import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
ANCILLARY = (
    "https://github.com/ramSeraph/india_topo_maps/releases/download/soi-ancillary/"
)
ARCHIVES = {
    "CMPDI_INDEX.zip": "3381f48d00c06f18da04edd8e5247b7ebe4a07ab4c31588977387ae678621496",
    "SOI_FONTS.zip": "3fbf8e94a4b3ba1a285aa853cd4a5cbf98109664bbba18035558579dabcbf221",
}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url, path, expected):
    if path.is_file() and digest(path) == expected:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        subprocess.run(
            [
                "curl",
                "--fail",
                "--silent",
                "--show-error",
                "--location",
                "--connect-timeout",
                "20",
                "--speed-limit",
                "100",
                "--speed-time",
                "30",
                "--retry",
                "4",
                "--output",
                str(temp),
                url,
            ],
            check=True,
        )
        if digest(temp) != expected:
            raise ValueError(f"Source checksum mismatch for {path.name}")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def ancillary(data):
    for name, expected in ARCHIVES.items():
        archive = data / name
        download(ANCILLARY + name, archive, expected)
        with ZipFile(archive) as z:
            if name == "CMPDI_INDEX.zip":
                members = ["CMPDI_INDEX_FOR_REFERENCE/CMPDI_INDEX.kmz"]
                target = data / "CMPDI_INDEX"
            else:
                members = [
                    s
                    for s in z.namelist()
                    if s.startswith("SOI_FONTS/") and s.lower().endswith(".ttf")
                ]
                target = data / "SOI_FONTS"
            target.mkdir(parents=True, exist_ok=True)
            for member in members:
                with (
                    z.open(member) as src,
                    (target / Path(member).name).open("wb") as dst,
                ):
                    shutil.copyfileobj(src, dst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "sheets",
        nargs="*",
        help="PDF stems, e.g. AURANGA_23. Omit for the entire release.",
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    with (ROOT / "source_sheets.csv").open() as f:
        rows = {Path(row["name"]).stem: row for row in csv.DictReader(f)}
    unknown = set(args.sheets) - rows.keys()
    if unknown:
        parser.error(f"Unknown sheets: {sorted(unknown)}")
    ancillary(args.data)
    for stem in args.sheets or rows:
        row = rows[stem]
        download(row["url"], args.data / "raw" / row["name"], row["sha256"])


if __name__ == "__main__":
    main()
