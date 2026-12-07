# Copyright 2016 Ian Cordasco
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Test functions useful across twine's tests."""

import base64
import hashlib
import io
import json
import os
import pathlib
import tarfile
import textwrap
import zipfile

TESTS_DIR = pathlib.Path(__file__).parent
FIXTURES_DIR = os.path.join(TESTS_DIR, "fixtures")
SDIST_FIXTURE = os.path.join(FIXTURES_DIR, "twine-1.5.0.tar.gz")
WHEEL_FIXTURE = os.path.join(FIXTURES_DIR, "twine-4.0.2-py3-none-any.whl")
NEW_SDIST_FIXTURE = os.path.join(FIXTURES_DIR, "twine-1.6.5.tar.gz")
NEW_WHEEL_FIXTURE = os.path.join(FIXTURES_DIR, "twine-6.2.0-py3-none-any.whl")


def build_archive(path, name, archive_format, files):
    filepath = path / f"{name}.{archive_format}"

    if archive_format == "tar.gz":
        with tarfile.open(filepath, "x:gz") as archive:
            for mname, content in files.items():
                if isinstance(content, tarfile.TarInfo):
                    content.name = mname
                    archive.addfile(content)
                else:
                    data = textwrap.dedent(content).encode("utf8")
                    member = tarfile.TarInfo(mname)
                    member.size = len(data)
                    archive.addfile(member, io.BytesIO(data))
        return filepath

    if archive_format == "zip":
        with zipfile.ZipFile(filepath, mode="w") as archive:
            for mname, content in files.items():
                archive.writestr(mname, textwrap.dedent(content))
        return filepath

    raise ValueError(format)


def build_wheel(path, name="example", version="1.0.0", files=None):
    """Build a minimal wheel with valid metadata in the given directory."""
    dist_info = f"{name}-{version}.dist-info"
    wheel_files = {
        f"{dist_info}/METADATA": (
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        ),
        f"{dist_info}/WHEEL": "Wheel-Version: 1.0\n",
    }
    wheel_files.update(files or {})
    filepath = build_archive(
        path, f"{name}-{version}-py3-none-any", "zip", wheel_files
    )
    filepath.with_suffix(".whl").unlink(missing_ok=True)
    return filepath.rename(filepath.with_suffix(".whl"))


def sha256(path):
    """Return the SHA-256 hexdigest of the file at the given path."""
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def build_attestation(path, subject_name, subject_sha256):
    """Write a PEP 740-style attestation declaring a SHA-256 subject."""
    statement = {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": subject_name, "digest": {"sha256": subject_sha256}}],
        "predicateType": "https://docs.pypi.org/attestations/publish/v1",
        "predicate": {},
    }
    attestation = {
        "version": 1,
        "attestation_bundles": [
            {
                "publisher": {"kind": "GitHub"},
                "attestations": [
                    {
                        "verification_material": {},
                        "envelope": {
                            "statement": base64.b64encode(
                                json.dumps(statement).encode()
                            ).decode(),
                            "signature": "c2lnbmF0dXJl",
                        },
                    }
                ],
            }
        ],
    }
    filepath = path / f"{subject_name}.publish.attestation"
    filepath.write_text(json.dumps(attestation))
    return filepath
