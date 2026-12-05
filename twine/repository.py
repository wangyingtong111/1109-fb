# Copyright 2015 Ian Cordasco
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
import enum
import logging
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

import requests
import requests_toolbelt
import rich.progress
from rich import print

from twine import package as package_file
from twine.utils import make_requests_session

LEGACY_PYPI = "https://pypi.python.org/"
LEGACY_TEST_PYPI = "https://testpypi.python.org/"
WAREHOUSE = "https://upload.pypi.org/"
OLD_WAREHOUSE = "https://upload.pypi.io/"
TEST_WAREHOUSE = "https://test.pypi.org/"
WAREHOUSE_WEB = "https://pypi.org/"

logger = logging.getLogger(__name__)


class UploadPrecheckStatus(enum.Enum):
    """Outcome of a content-aware pre-upload check.

    The check compares the local package's content digests against the
    digests advertised by the index for the release of the same name.
    """

    #: The index lists no file with the package's filename.
    NOT_PRESENT = "not_present"
    #: Every comparable digest matches the local package.
    MATCH = "match"
    #: At least one comparable digest differs from the local package.
    CONFLICT = "conflict"
    #: A same-named file exists but advertises no comparable digest.
    UNVERIFIABLE = "unverifiable"


class DigestComparison(NamedTuple):
    """The result of comparing one digest algorithm against the index."""

    algorithm: str
    local_digest: Optional[str]
    index_digest: Optional[str]
    matches: Optional[bool]


class IndexedPackage(NamedTuple):
    """A single file entry returned by the index for a release."""

    filename: str
    url: Optional[str]
    digests: Dict[str, str]
    raw: Dict[str, Any]


class EntryVerdict(NamedTuple):
    """The verdict computed for a single same-named index entry."""

    indexed_package: IndexedPackage
    status: UploadPrecheckStatus
    digest_comparisons: List[DigestComparison]


class UploadPrecheckResult(NamedTuple):
    """The outcome of :meth:`Repository.precheck_package`.

    ``releases`` is the exact index response data the verdict was derived
    from, so the conclusion stays tied to the index version actually
    consulted rather than to a possibly stale process-wide cache.
    """

    status: UploadPrecheckStatus
    package: "package_file.PackageFile"
    message: str
    entries: List[EntryVerdict]
    releases: Dict[str, List[Dict[str, Any]]]


#: Maps the digest field names used by the PyPI JSON API to the digest
#: attributes computed locally on :class:`~twine.package.PackageFile`.
_INDEX_DIGEST_FIELDS: Dict[str, str] = {
    "sha256": "sha2_digest",
    "blake2b": "blake2_256_digest",
}


class Repository:
    def __init__(
        self,
        repository_url: str,
        username: Optional[str],
        password: Optional[str],
        disable_progress_bar: bool = False,
    ) -> None:
        self.url = repository_url

        self.session = make_requests_session()
        # requests.Session.auth should be Union[None, Tuple[str, str], ...]
        # But username or password could be None
        # See TODO for utils.RepositoryConfig
        self.session.auth = (
            (username or "", password or "") if username or password else None
        )
        logger.info(f"username: {username if username else '<empty>'}")
        logger.info(f"password: <{'hidden' if password else 'empty'}>")

        # Working around https://github.com/python/typing/issues/182
        self._releases_json_data: Dict[str, Dict[str, Any]] = {}
        self.disable_progress_bar = disable_progress_bar

    def close(self) -> None:
        self.session.close()

    @staticmethod
    def _convert_metadata_to_list_of_tuples(
        data: package_file.PackageMetadata,
    ) -> List[Tuple[str, Any]]:
        # This does what ``warehouse.forklift.parse_form_metadata()`` does, in reverse.
        data_to_send: List[Tuple[str, Any]] = []
        for key, value in data.items():
            if key == "gpg_signature":
                assert isinstance(value, tuple)
                data_to_send.append((key, value))
            elif key == "project_urls":
                assert isinstance(value, dict)
                for name, url in value.items():
                    data_to_send.append((key, f"{name}, {url}"))
            elif key == "keywords":
                assert isinstance(value, list)
                data_to_send.append((key, ", ".join(value)))
            elif isinstance(value, (list, tuple)):
                data_to_send.extend((key, item) for item in value)
            else:
                assert isinstance(value, str)
                data_to_send.append((key, value))
        return data_to_send

    def set_certificate_authority(self, cacert: Optional[str]) -> None:
        if cacert:
            self.session.verify = cacert

    def set_client_certificate(self, clientcert: Optional[str]) -> None:
        if clientcert:
            self.session.cert = clientcert

    def _upload(self, package: package_file.PackageFile) -> requests.Response:
        print(f"Uploading {package.basefilename}")

        metadata = package.metadata_dictionary()
        data_to_send = self._convert_metadata_to_list_of_tuples(metadata)
        data_to_send.append((":action", "file_upload"))
        data_to_send.append(("protocol_version", "1"))
        with open(package.filename, "rb") as fp:
            data_to_send.append(
                (
                    "content",
                    (package.basefilename, fp, "application/octet-stream"),
                )
            )
            encoder = requests_toolbelt.MultipartEncoder(data_to_send)

            with rich.progress.Progress(
                "[progress.percentage]{task.percentage:>3.0f}%",
                rich.progress.BarColumn(),
                rich.progress.DownloadColumn(),
                "•",
                rich.progress.TimeRemainingColumn(
                    compact=True,
                    elapsed_when_finished=True,
                ),
                "•",
                rich.progress.TransferSpeedColumn(),
                disable=self.disable_progress_bar,
            ) as progress:
                task_id = progress.add_task("", total=encoder.len)

                monitor = requests_toolbelt.MultipartEncoderMonitor(
                    encoder,
                    lambda monitor: progress.update(
                        task_id,
                        completed=monitor.bytes_read,
                    ),
                )

                resp = self.session.post(
                    self.url,
                    data=monitor,
                    allow_redirects=False,
                    headers={"Content-Type": monitor.content_type},
                )

        return resp

    def upload(
        self, package: package_file.PackageFile, max_redirects: int = 5
    ) -> requests.Response:
        number_of_redirects = 0
        while number_of_redirects < max_redirects:
            resp = self._upload(package)

            if resp.status_code == requests.codes.OK:
                return resp
            if 500 <= resp.status_code < 600:
                number_of_redirects += 1
                logger.warning(
                    f'Received "{resp.status_code}: {resp.reason}"'
                    "\nPackage upload appears to have failed."
                    f" Retry {number_of_redirects} of {max_redirects}."
                )
            else:
                return resp

        return resp

    def package_is_uploaded(
        self, package: package_file.PackageFile, bypass_cache: bool = False
    ) -> bool:
        """Determine if a package has been uploaded to PyPI already.

        .. warning:: This does not support indexes other than PyPI or TestPyPI

        :param package:
            The package file that will otherwise be uploaded.
        :type package:
            :class:`~twine.package.PackageFile`
        :param bypass_cache:
            Force a request to PyPI.
        :type bypass_cache:
            bool
        :returns:
            True if package has already been uploaded, False otherwise
        :rtype:
            bool
        """
        # NOTE(sigmavirus24): Not all indices are PyPI and pypi.io doesn't
        # have a similar interface for finding the package versions.
        if not self.url.startswith((LEGACY_PYPI, WAREHOUSE, OLD_WAREHOUSE)):
            return False

        safe_name = package.safe_name
        releases = None

        if not bypass_cache:
            releases = self._releases_json_data.get(safe_name)

        if releases is None:
            url = f"{LEGACY_PYPI}pypi/{safe_name}/json"
            headers = {"Accept": "application/json"}
            response = self.session.get(url, headers=headers)
            if response.status_code == 200:
                releases = response.json()["releases"]
            else:
                releases = {}
            self._releases_json_data[safe_name] = releases

        packages = releases.get(package.version, [])

        for uploaded_package in packages:
            if uploaded_package["filename"] == package.basefilename:
                return True

        return False

    def _fetch_releases(
        self, safe_name: str, bypass_cache: bool
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Fetch the release data for ``safe_name`` from the index.

        When ``bypass_cache`` is ``True`` (the default for pre-checks), the
        process-wide cache is neither read nor updated, so a retry cannot
        reuse a stale global result.
        """
        if not bypass_cache:
            cached = self._releases_json_data.get(safe_name)
            if cached is not None:
                return cached

        url = f"{LEGACY_PYPI}pypi/{safe_name}/json"
        headers = {"Accept": "application/json"}
        response = self.session.get(url, headers=headers)
        if response.status_code == 200:
            releases: Dict[str, List[Dict[str, Any]]] = response.json()["releases"]
        else:
            releases = {}

        if not bypass_cache:
            self._releases_json_data[safe_name] = releases
        return releases

    @staticmethod
    def _indexed_packages(
        entry: Dict[str, Any],
    ) -> IndexedPackage:
        """Build an :class:`IndexedPackage` from a raw JSON API entry."""
        digests = entry.get("digests")
        if not isinstance(digests, dict):
            digests = {}
        return IndexedPackage(
            filename=entry.get("filename", ""),
            url=entry.get("url"),
            digests={
                algorithm: str(value)
                for algorithm, value in digests.items()
                if value
            },
            raw=entry,
        )

    @staticmethod
    def _compare_entry_digests(
        package: package_file.PackageFile, indexed_package: IndexedPackage
    ) -> List[DigestComparison]:
        """Compare every digest advertised by the index with the local file."""
        comparisons: List[DigestComparison] = []
        for algorithm, package_attribute in _INDEX_DIGEST_FIELDS.items():
            index_digest = indexed_package.digests.get(algorithm)
            local_digest = getattr(package, package_attribute)
            matches: Optional[bool]
            if index_digest is None or local_digest is None:
                matches = None
            else:
                matches = index_digest == local_digest
            comparisons.append(
                DigestComparison(
                    algorithm=algorithm,
                    local_digest=local_digest,
                    index_digest=index_digest,
                    matches=matches,
                )
            )
        return comparisons

    @classmethod
    def _evaluate_entry(
        cls,
        package: package_file.PackageFile,
        indexed_package: IndexedPackage,
    ) -> EntryVerdict:
        """Compute the verdict for a single same-named index entry."""
        comparisons = cls._compare_entry_digests(package, indexed_package)
        comparable = [
            comparison
            for comparison in comparisons
            if comparison.matches is not None
        ]
        if not comparable:
            status = UploadPrecheckStatus.UNVERIFIABLE
        elif all(comparison.matches for comparison in comparable):
            status = UploadPrecheckStatus.MATCH
        else:
            status = UploadPrecheckStatus.CONFLICT
        return EntryVerdict(
            indexed_package=indexed_package,
            status=status,
            digest_comparisons=comparisons,
        )

    @staticmethod
    def _overall_status(verdicts: List[EntryVerdict]) -> UploadPrecheckStatus:
        """Combine per-entry verdicts into a single conservative verdict."""
        if any(
            verdict.status is UploadPrecheckStatus.CONFLICT for verdict in verdicts
        ):
            return UploadPrecheckStatus.CONFLICT
        if any(
            verdict.status is UploadPrecheckStatus.UNVERIFIABLE
            for verdict in verdicts
        ):
            return UploadPrecheckStatus.UNVERIFIABLE
        if any(verdict.status is UploadPrecheckStatus.MATCH for verdict in verdicts):
            return UploadPrecheckStatus.MATCH
        return UploadPrecheckStatus.NOT_PRESENT

    @staticmethod
    def _precheck_message(
        package: package_file.PackageFile,
        status: UploadPrecheckStatus,
        verdicts: List[EntryVerdict],
    ) -> str:
        """Build a readable, self-contained explanation of the verdict."""
        filename = package.basefilename
        if status is UploadPrecheckStatus.NOT_PRESENT:
            if not verdicts:
                return (
                    f"{filename} was not found on the index; its contents "
                    "cannot be compared before upload."
                )
            return (
                f"{filename} exists on the index but none of its entries "
                "advertise a comparable digest."
            )
        if status is UploadPrecheckStatus.MATCH:
            return (
                f"{filename} already exists and its content digests match "
                "the local file; it is safe to skip."
            )

        lines = [f"{filename} already exists on the index."]
        if status is UploadPrecheckStatus.UNVERIFIABLE:
            lines.append(
                "The index entry does not advertise a comparable digest, so "
                "the contents cannot be confirmed as identical."
            )
        else:
            lines.append(
                "One or more content digests differ from the local file; "
                "the existing file is not the same content."
            )
        for verdict in verdicts:
            lines.append(
                f"Entry {verdict.indexed_package.filename!r} "
                f"({verdict.status.value}):"
            )
            for comparison in verdict.digest_comparisons:
                lines.append(
                    "  "
                    f"{comparison.algorithm}: local={comparison.local_digest!r} "
                    f"index={comparison.index_digest!r}"
                )
        return "\n".join(lines)

    def precheck_package(
        self,
        package: package_file.PackageFile,
        bypass_cache: bool = True,
    ) -> UploadPrecheckResult:
        """Check whether an existing index file has the same contents.

        Unlike :meth:`package_is_uploaded`, which only checks the filename,
        this compares the local package's content digests against the
        digests advertised by the index. It must be opted into explicitly;
        the filename-only flow remains available via
        :meth:`package_is_uploaded`.

        Only entries whose filename equals ``package.basefilename`` are
        considered, so other multi-platform artifacts of the same release
        do not influence the verdict.

        :param package:
            The local package file to compare with the index.
        :param bypass_cache:
            Force a fresh request to the index instead of using the
            process-wide release cache. Defaults to ``True`` so retries do
            not reuse stale data.
        :returns:
            An :class:`UploadPrecheckResult` carrying the status, a readable
            message, per-entry digest details, and the exact release data
            from the index that the verdict was derived from.
        """
        # Keep parity with package_is_uploaded(): content comparison relies on
        # the PyPI JSON API, which other indexes do not provide.
        if not self.url.startswith((LEGACY_PYPI, WAREHOUSE, OLD_WAREHOUSE)):
            return UploadPrecheckResult(
                status=UploadPrecheckStatus.NOT_PRESENT,
                package=package,
                message=(
                    f"{package.basefilename} cannot be content-checked: this "
                    "index does not support the PyPI JSON API."
                ),
                entries=[],
                releases={},
            )

        releases = self._fetch_releases(package.safe_name, bypass_cache)
        raw_entries = releases.get(package.version, [])

        verdicts = [
            self._evaluate_entry(package, self._indexed_packages(entry))
            for entry in raw_entries
            if entry.get("filename") == package.basefilename
        ]
        status = self._overall_status(verdicts)
        message = self._precheck_message(package, status, verdicts)
        return UploadPrecheckResult(
            status=status,
            package=package,
            message=message,
            entries=verdicts,
            releases=releases,
        )

    def release_urls(self, packages: List[package_file.PackageFile]) -> Set[str]:
        if self.url.startswith(WAREHOUSE):
            url = WAREHOUSE_WEB
        elif self.url.startswith(TEST_WAREHOUSE):
            url = TEST_WAREHOUSE
        else:
            return set()

        return {
            f"{url}project/{package.safe_name}/{package.version}/"
            for package in packages
        }

    def verify_package_integrity(self, package: package_file.PackageFile) -> None:
        # TODO(sigmavirus24): Add a way for users to download the package and
        # check its hash against what it has locally.
        pass
