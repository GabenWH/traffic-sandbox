"""Compare the public compiler to the pinned private build, without extracting."""
import hashlib
from pathlib import Path
import sys
import zipfile

EXPECTED = '6894b3fc4b14639d9a0856deb2ee44a2efd3912cdbd9f6610e1248f96178e56b'
ROOT = Path(__file__).resolve().parent


def check(path):
    with open(path, 'rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != EXPECTED:
            raise SystemExit("Wrong archive. Do not use it.")
        names = (ROOT / 'SOURCES').read_text().splitlines()
        with zipfile.ZipFile(f) as z:
            for name in names:
                if z.read(name) != (ROOT / name).read_bytes():
                    raise SystemExit(f"Source differs: {name}")
    print(f"Verified pinned archive and {len(names)} source files. Runtime HOLD.")


if __name__ == '__main__':
    check(sys.argv[1])
