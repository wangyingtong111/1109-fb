"""Module containing the logic for the ``twine`` sub-commands.

The contents of this package are not a public API. For more details, see
https://github.com/pypa/twine/issues/194 and https://github.com/pypa/twine/issues/665.
"""

# Copyright 2013 Donald Stufft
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
import fnmatch
import glob
import json
import logging
import os.path
from typing import Dict, List, NamedTuple, Optional, Set

from twine import exceptions
from twine import package as package_file

__all__: List[str] = []

logger = logging.getLogger(__name__)


def _group_wheel_files_first(files: List[str]) -> List[str]:
    if not any(fname for fname in files if fname.endswith(".whl")):
        # Return early if there's no wheel files
        return files

    files.sort(key=lambda x: -1 if x.endswith(".whl") else 0)

    return files


def _find_dists(dists: List[str]) -> List[str]:
    uploads = []
    for filename in dists:
        if os.path.exists(filename):
            uploads.append(filename)
            continue
        # The filename didn't exist so it may be a glob
        files = glob.glob(filename)
        # If nothing matches, files is []
        if not files:
            raise exceptions.InvalidDistribution(
                "Cannot find file (or expand pattern): '%s'" % filename
            )
        # Otherwise, files will be filenames that exist
        uploads.extend(files)
    return _group_wheel_files_first(uploads)


class Inputs(NamedTuple):
    """Represents structured user inputs."""

    dists: List[str]
    signatures: Dict[str, str]
    attestations_by_dist: Dict[str, List[str]]


def _split_inputs(
    inputs: List[str],
) -> Inputs:
    """
    Split the unstructured list of input files provided by the user into groups.

    Three groups are returned: upload files (i.e. dists), signatures, and attestations.

    Upload files are returned as a linear list, signatures are returned as a
    dict of ``basename -> path``, and attestations are returned as a dict of
    ``dist-path -> [attestation-path]``. Attestations that declare SHA-256
    digests are attributed to the distributions whose contents match those
    digests.
    """
    signatures = {os.path.basename(i): i for i in fnmatch.filter(inputs, "*.asc")}
    attestations = fnmatch.filter(inputs, "*.*.attestation")
    dists = [
        dist
        for dist in inputs
        if dist not in (set(signatures.values()) | set(attestations))
    ]

    attestations_by_dist = _attribute_attestations(dists, attestations)

    return Inputs(dists, signatures, attestations_by_dist)


def _declared_digests(attestation: str) -> Set[str]:
    """Return the SHA-256 digests declared by an attestation file.

    Returns an empty set if the attestation cannot be read or declares no
    digests; unreadable or malformed attestations are reported when they
    are loaded for upload.
    """
    try:
        with open(attestation, "rb") as att:
            loaded = json.load(att)
    except (OSError, ValueError):
        return set()
    return {s.sha256 for s in package_file.attestation_subjects(loaded)}


def _attribute_attestations(
    dists: List[str], attestations: List[str]
) -> Dict[str, List[str]]:
    """Attribute each attestation to the distribution(s) it belongs to.

    Attestations are matched to distributions by filename. When several
    distributions share the same basename (e.g. identical filenames built
    in different directories), an attestation that declares SHA-256 digests
    for its subjects is attributed only to the distributions whose contents
    hash to a declared digest.
    """
    attestations_by_dist: Dict[str, List[str]] = {dist: [] for dist in dists}
    digests_by_dist: Dict[str, Optional[str]] = {}

    def _sha256(dist: str) -> Optional[str]:
        if dist not in digests_by_dist:
            hasher = package_file.HashManager(dist)
            hasher.hash()
            digests_by_dist[dist] = hasher.hexdigest().sha2
        return digests_by_dist[dist]

    for attestation in attestations:
        attestation_basename = os.path.basename(attestation)
        candidates = [
            dist
            for dist in dists
            if attestation_basename.startswith(os.path.basename(dist))
        ]

        declared = _declared_digests(attestation)
        if len(candidates) <= 1 or not declared:
            # Unambiguous (or digest-less) attestations keep the historical
            # filename-based attribution; any declared digest is verified
            # against the file contents when the package is prepared.
            matches = candidates
        else:
            matches = [dist for dist in candidates if _sha256(dist) in declared]
            if not matches:
                candidates_with_digests = ", ".join(
                    f"{dist} ({_sha256(dist)})" for dist in candidates
                )
                raise exceptions.InvalidDistribution(
                    f"Attestation {attestation} does not attest to any "
                    f"distribution named {os.path.basename(candidates[0])}: "
                    f"it declares SHA-256 digest(s) {', '.join(sorted(declared))}, "
                    f"but the candidates hash to {candidates_with_digests}"
                )

            # An attestation sitting next to a same-named distribution it
            # does not attest to indicates mixed-up inputs: refuse to guess
            # whether it belongs to the neighbor or to the match elsewhere.
            attestation_dir = os.path.dirname(os.path.abspath(attestation))
            for dist in candidates:
                if dist in matches:
                    continue
                if os.path.dirname(os.path.abspath(dist)) == attestation_dir:
                    raise exceptions.InvalidDistribution(
                        f"Attestation {attestation} does not attest to the "
                        f"adjacent distribution {dist}: it declares SHA-256 "
                        f"digest(s) {', '.join(sorted(declared))}, but "
                        f"{dist} hashes to {_sha256(dist)}. Pair each "
                        "attestation with the distribution it was produced "
                        "for."
                    )

            logger.info(
                "Attributing %s to %s by SHA-256 digest",
                attestation,
                ", ".join(matches),
            )

        for dist in matches:
            attestations_by_dist[dist].append(attestation)

    return attestations_by_dist
