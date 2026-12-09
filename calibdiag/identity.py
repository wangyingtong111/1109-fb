"""Image fingerprints used to bind a report to the actual ELF file."""

from __future__ import annotations

import hashlib

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import NoteSection

from .model import ImageIdentity


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_build_id(elffile: ELFFile) -> str | None:
    """Return the GNU build-id (hex), or ``None`` when the image has none."""

    for section in elffile.iter_sections():
        if not isinstance(section, NoteSection):
            continue
        for note in section.iter_notes():
            if note["n_type"] == "NT_GNU_BUILD_ID":
                return str(note["n_desc"])
    return None


def read_image_identity(path: str, elffile: ELFFile | None = None) -> ImageIdentity:
    sha = file_sha256(path)
    if elffile is None:
        with open(path, "rb") as stream:
            build_id = read_build_id(ELFFile(stream))
    else:
        build_id = read_build_id(elffile)
    return ImageIdentity(path=path, sha256=sha, build_id=build_id)
