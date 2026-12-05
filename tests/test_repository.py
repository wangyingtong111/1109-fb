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
import logging
import json
from contextlib import contextmanager
from typing import Dict, List, Optional

import packaging
import pretend
import pytest
import requests
from packaging import version

from twine import package
from twine import repository
from twine import utils

from . import helpers


@pytest.fixture()
def default_repo():
    return repository.Repository(
        repository_url=utils.DEFAULT_REPOSITORY,
        username="username",
        password="password",
    )


def test_gpg_signature_structure_is_preserved():
    """Preserve 'gpg_signature' key when converting metadata."""
    data = {
        "gpg_signature": ("filename.asc", "filecontent"),
    }

    tuples = repository.Repository._convert_metadata_to_list_of_tuples(data)
    assert tuples == [("gpg_signature", ("filename.asc", "filecontent"))]


def test_iterables_are_flattened():
    """Flatten iterable metadata to list of tuples."""
    data = {
        "platform": ["UNKNOWN"],
    }

    tuples = repository.Repository._convert_metadata_to_list_of_tuples(data)
    assert tuples == [("platform", "UNKNOWN")]

    data = {
        "platform": ["UNKNOWN", "ANOTHERPLATFORM"],
    }

    tuples = repository.Repository._convert_metadata_to_list_of_tuples(data)
    assert tuples == [("platform", "UNKNOWN"), ("platform", "ANOTHERPLATFORM")]


def test_all_metadata_fields_are_flattened(monkeypatch):
    """Verify that package metadata fields are correctly flattened."""
    if version.Version(packaging.__version__) < version.Version("24.1"):
        # All metadata fields up to metadata version 2.3
        metadata = open("tests/fixtures/everything.metadata23")
    else:
        # All metadata fields up to metadata version 2.4
        metadata = open("tests/fixtures/everything.metadata24")
    monkeypatch.setattr(package.wheel.Wheel, "read", metadata.read)
    filename = "tests/fixtures/twine-4.0.2-py3-none-any.whl"
    data = package.PackageFile.from_filename(
        filename, comment="comment"
    ).metadata_dictionary()
    tuples = repository.Repository._convert_metadata_to_list_of_tuples(data)
    # Verifies that all metadata fields parsed by ``packaging.metadata`` are
    # correctly flattened into a list of (str, str) tuples. This does not
    # apply to the ``gpg_signature`` field, but this field is not added here
    # as there are specific tests for it.
    for key, value in tuples:
        assert isinstance(key, str)
        assert isinstance(value, str)


def test_set_client_certificate(default_repo):
    """Set client certificate for session."""
    assert default_repo.session.cert is None

    default_repo.set_client_certificate(("/path/to/cert", "/path/to/key"))
    assert default_repo.session.cert == ("/path/to/cert", "/path/to/key")


def test_set_certificate_authority(default_repo):
    """Set certificate authority for session."""
    assert default_repo.session.verify is True

    default_repo.set_certificate_authority("/path/to/cert")
    assert default_repo.session.verify == "/path/to/cert"


def test_make_user_agent_string(default_repo):
    """Add twine to User-Agent session header."""
    assert "twine/" in default_repo.session.headers["User-Agent"]


def response_with(**kwattrs):
    resp = requests.Response()
    for attr, value in kwattrs.items():
        if hasattr(resp, attr):
            setattr(resp, attr, value)

    return resp


def test_package_is_uploaded_404s(default_repo):
    """Return False when the project API response status isn't 200."""
    default_repo.session = pretend.stub(
        get=lambda url, headers: response_with(status_code=404)
    )
    package = pretend.stub(safe_name="fake", version="2.12.0")

    assert default_repo.package_is_uploaded(package) is False


def test_package_is_uploaded_200s_with_no_releases(default_repo):
    """Return False when the list of releases for a project is empty."""
    default_repo.session = pretend.stub(
        get=lambda url, headers: response_with(
            status_code=200, _content=b'{"releases": {}}', _content_consumed=True
        ),
    )
    package = pretend.stub(safe_name="fake", version="2.12.0")

    assert default_repo.package_is_uploaded(package) is False


def test_package_is_uploaded_with_releases_using_cache(default_repo):
    """Return True when the package is in the releases cache."""
    default_repo._releases_json_data = {"fake": {"0.1": [{"filename": "fake.whl"}]}}
    package = pretend.stub(
        safe_name="fake",
        version="0.1",
        basefilename="fake.whl",
    )

    assert default_repo.package_is_uploaded(package) is True


def test_package_is_uploaded_with_releases_not_using_cache(default_repo):
    """Return True when the package is in the list of releases for a project."""
    default_repo.session = pretend.stub(
        get=lambda url, headers: response_with(
            status_code=200,
            _content=b'{"releases": {"0.1": [{"filename": "fake.whl"}]}}',
            _content_consumed=True,
        ),
    )
    package = pretend.stub(
        safe_name="fake",
        version="0.1",
        basefilename="fake.whl",
    )

    assert default_repo.package_is_uploaded(package, bypass_cache=True) is True


def test_package_is_uploaded_different_filenames(default_repo):
    """Return False when the package is not in the list of releases for a project."""
    default_repo.session = pretend.stub(
        get=lambda url, headers: response_with(
            status_code=200,
            _content=b'{"releases": {"0.1": [{"filename": "fake.whl"}]}}',
            _content_consumed=True,
        ),
    )
    package = pretend.stub(
        safe_name="fake",
        version="0.1",
        basefilename="foo.whl",
    )

    assert default_repo.package_is_uploaded(package) is False


@pytest.mark.parametrize("disable_progress_bar", [True, False])
def test_disable_progress_bar_is_forwarded_to_rich(
    monkeypatch, tmpdir, disable_progress_bar, default_repo
):
    """Toggle display of upload progress bar."""

    @contextmanager
    def ProgressStub(*args, **kwargs):
        assert "disable" in kwargs
        assert kwargs["disable"] == disable_progress_bar
        yield pretend.stub(
            add_task=lambda description, total: None,
            update=lambda task_id, completed: None,
        )

    monkeypatch.setattr(repository.rich.progress, "Progress", ProgressStub)
    default_repo.disable_progress_bar = disable_progress_bar

    default_repo.session = pretend.stub(
        post=lambda url, data, allow_redirects, headers: response_with(status_code=200)
    )

    fakefile = tmpdir.join("fake.whl")
    fakefile.write(".")

    def dictfunc():
        return {"name": "fake"}

    package = pretend.stub(
        safe_name="fake",
        metadata=pretend.stub(version="2.12.0"),
        basefilename="fake.whl",
        filename=str(fakefile),
        metadata_dictionary=dictfunc,
    )

    default_repo.upload(package)


def test_upload_retry(tmpdir, default_repo, caplog):
    """Print retry messages when the upload response indicates a server error."""
    default_repo.disable_progress_bar = True

    default_repo.session = pretend.stub(
        post=lambda url, data, allow_redirects, headers: response_with(
            status_code=500, reason="Internal server error"
        )
    )

    fakefile = tmpdir.join("fake.whl")
    fakefile.write(".")

    package = pretend.stub(
        safe_name="fake",
        metadata=pretend.stub(version="2.12.0"),
        basefilename="fake.whl",
        filename=str(fakefile),
        metadata_dictionary=lambda: {"name": "fake"},
    )

    # Upload with default max_redirects of 5
    default_repo.upload(package)

    assert caplog.messages == [
        (
            'Received "500: Internal server error"\n'
            f"Package upload appears to have failed. Retry {i} of 5."
        )
        for i in range(1, 6)
    ]

    caplog.clear()

    # Upload with custom max_redirects of 3
    default_repo.upload(package, 3)

    assert caplog.messages == [
        (
            'Received "500: Internal server error"\n'
            f"Package upload appears to have failed. Retry {i} of 3."
        )
        for i in range(1, 4)
    ]


@pytest.mark.parametrize(
    "package_meta,repository_url,release_urls",
    [
        # Single package
        (
            [("fake", "2.12.0")],
            utils.DEFAULT_REPOSITORY,
            {"https://pypi.org/project/fake/2.12.0/"},
        ),
        # Single package to testpypi
        (
            [("fake", "2.12.0")],
            utils.TEST_REPOSITORY,
            {"https://test.pypi.org/project/fake/2.12.0/"},
        ),
        # Multiple packages (faking a wheel and an sdist)
        (
            [("fake", "2.12.0"), ("fake", "2.12.0")],
            utils.DEFAULT_REPOSITORY,
            {"https://pypi.org/project/fake/2.12.0/"},
        ),
        # Multiple releases
        (
            [("fake", "2.12.0"), ("fake", "2.12.1")],
            utils.DEFAULT_REPOSITORY,
            {
                "https://pypi.org/project/fake/2.12.0/",
                "https://pypi.org/project/fake/2.12.1/",
            },
        ),
        # Not pypi
        ([("fake", "2.12.0")], "http://devpi.example.com", set()),
        # No packages
        ([], utils.DEFAULT_REPOSITORY, set()),
    ],
)
def test_release_urls(package_meta, repository_url, release_urls):
    """Generate a set of PyPI release URLs for a list of packages."""
    packages = [
        pretend.stub(safe_name=name, version=version) for name, version in package_meta
    ]

    repo = repository.Repository(
        repository_url=repository_url,
        username="username",
        password="password",
    )

    assert repo.release_urls(packages) == release_urls


def test_package_is_uploaded_incorrect_repo_url():
    """Return False when using an incorrect repository URL."""
    repo = repository.Repository(
        repository_url="https://bad.repo.com/legacy",
        username="username",
        password="password",
    )

    repo.url = "https://bad.repo.com/legacy"

    assert repo.package_is_uploaded(None) is False


def _json_response(payload: object) -> requests.Response:
    """Build a fake 200 JSON response without performing any network I/O."""
    return response_with(
        status_code=200,
        _content=json.dumps(payload).encode("utf-8"),
        _content_consumed=True,
    )


def _release_entry(
    filename: str,
    *,
    sha256: Optional[str] = None,
    blake2b: Optional[str] = None,
    url: str = "https://files.pythonhosted.org/packages/example",
    **extra: object,
) -> Dict[str, object]:
    """Build a single entry as returned by the PyPI JSON API."""
    digests: Dict[str, str] = {}
    if sha256 is not None:
        digests["sha256"] = sha256
    if blake2b is not None:
        digests["blake2b"] = blake2b
    entry: Dict[str, object] = {
        "filename": filename,
        "url": url,
        "digests": digests,
    }
    entry.update(extra)
    return entry


def _repo_with_releases(
    releases: Dict[str, List[Dict[str, object]]],
) -> repository.Repository:
    """Return a repository whose session serves a local JSON response."""
    repo = repository.Repository(
        repository_url=utils.DEFAULT_REPOSITORY,
        username="username",
        password="password",
    )
    repo.session = pretend.stub(
        get=lambda url, headers: _json_response({"releases": releases})
    )
    return repo


def test_precheck_reports_match_on_equal_digest():
    """Report a confirmed match when the index advertises equal digests."""
    pkg = package.PackageFile.from_filename(helpers.WHEEL_FIXTURE, None)
    releases = {
        pkg.version: [
            _release_entry(
                pkg.basefilename,
                sha256=pkg.sha2_digest,
                blake2b=pkg.blake2_256_digest,
            )
        ]
    }
    repo = _repo_with_releases(releases)

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.MATCH
    assert result.package is pkg
    assert len(result.entries) == 1
    assert result.entries[0].status is repository.UploadPrecheckStatus.MATCH
    assert {
        (comparison.algorithm, comparison.matches)
        for comparison in result.entries[0].digest_comparisons
    } == {("sha256", True), ("blake2b", True)}
    assert result.releases == releases


def test_precheck_reports_conflict_on_different_digest():
    """Report a content conflict when a digest differs from the local file."""
    pkg = package.PackageFile.from_filename(helpers.WHEEL_FIXTURE, None)
    releases = {
        pkg.version: [
            _release_entry(pkg.basefilename, sha256="not-the-same-digest")
        ]
    }
    repo = _repo_with_releases(releases)

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.CONFLICT
    assert result.entries[0].status is repository.UploadPrecheckStatus.CONFLICT
    sha256_comparison = next(
        comparison
        for comparison in result.entries[0].digest_comparisons
        if comparison.algorithm == "sha256"
    )
    assert sha256_comparison.matches is False
    assert sha256_comparison.local_digest == pkg.sha2_digest
    assert sha256_comparison.index_digest == "not-the-same-digest"
    assert pkg.basefilename in result.message


def test_precheck_conflict_and_match_do_not_both_succeed():
    """One matching and one conflicting entry must end in a conflict.

    Two local artifacts of the same release are checked against a stub index
    listing same-named entries. The matching artifact is confirmed while the
    other one conflicts; the conflict must never be reported as a success.
    """
    wheel = package.PackageFile.from_filename(helpers.WHEEL_FIXTURE, None)
    sdist = package.PackageFile.from_filename(helpers.SDIST_FIXTURE, None)
    releases = {
        wheel.version: [
            _release_entry(
                wheel.basefilename,
                sha256=wheel.sha2_digest,
                blake2b=wheel.blake2_256_digest,
            )
        ],
        sdist.version: [
            _release_entry(sdist.basefilename, sha256="different-content")
        ],
    }
    repo = _repo_with_releases(releases)

    wheel_result = repo.precheck_package(wheel)
    sdist_result = repo.precheck_package(sdist)

    assert wheel_result.status is repository.UploadPrecheckStatus.MATCH
    assert sdist_result.status is repository.UploadPrecheckStatus.CONFLICT
    assert not (
        wheel_result.status is repository.UploadPrecheckStatus.CONFLICT
        or sdist_result.status is repository.UploadPrecheckStatus.MATCH
    )


def test_precheck_is_unverifiable_when_digest_field_missing():
    """Return a readable UNVERIFIABLE status without comparable digests."""
    pkg = package.PackageFile.from_filename(helpers.WHEEL_FIXTURE, None)
    releases = {
        pkg.version: [_release_entry(pkg.basefilename)]
    }
    repo = _repo_with_releases(releases)

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.UNVERIFIABLE
    assert result.entries[0].status is (
        repository.UploadPrecheckStatus.UNVERIFIABLE
    )
    assert all(
        comparison.matches is None
        for comparison in result.entries[0].digest_comparisons
    )
    assert result.message
    assert pkg.basefilename in result.message


def test_precheck_ignores_other_multi_platform_artifacts():
    """Only same-named entries of the same release are considered."""
    pkg = package.PackageFile.from_filename(helpers.WHEEL_FIXTURE, None)
    releases = {
        pkg.version: [
            _release_entry("twine-4.0.2-py3-none-musllinux_x86_64.whl"),
            _release_entry(
                pkg.basefilename,
                sha256=pkg.sha2_digest,
                blake2b=pkg.blake2_256_digest,
            ),
        ]
    }
    repo = _repo_with_releases(releases)

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.MATCH
    assert [entry.indexed_package.filename for entry in result.entries] == [
        pkg.basefilename
    ]


def test_precheck_not_present_when_no_same_named_entry():
    """Return NOT_PRESENT when the release has no matching filename."""
    pkg = package.PackageFile.from_filename(helpers.WHEEL_FIXTURE, None)
    releases = {pkg.version: [_release_entry("some-other-file.whl")]}
    repo = _repo_with_releases(releases)

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.NOT_PRESENT
    assert result.entries == []
    assert result.releases == releases


def test_precheck_duplicate_entries_keep_full_diagnostic_information():
    """Conflicting duplicate entries retain per-entry and per-digest details."""
    pkg = package.PackageFile.from_filename(helpers.WHEEL_FIXTURE, None)
    releases = {
        pkg.version: [
            _release_entry(
                pkg.basefilename,
                sha256=pkg.sha2_digest,
                blake2b=pkg.blake2_256_digest,
                url="https://files.example/first",
            ),
            _release_entry(
                pkg.basefilename,
                sha256="conflicting-digest",
                url="https://files.example/second",
            ),
        ]
    }
    repo = _repo_with_releases(releases)

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.CONFLICT
    statuses = [entry.status for entry in result.entries]
    assert repository.UploadPrecheckStatus.MATCH in statuses
    assert repository.UploadPrecheckStatus.CONFLICT in statuses
    assert [entry.indexed_package.url for entry in result.entries] == [
        "https://files.example/first",
        "https://files.example/second",
    ]
    # The readable message carries enough information for a publisher.
    assert pkg.basefilename in result.message
    assert "conflicting-digest" in result.message
    assert pkg.sha2_digest in result.message


def test_precheck_distinguishes_digest_algorithms_on_conflict():
    """A blake2 mismatch conflicts even when sha256 is unavailable locally."""
    pkg = pretend.stub(
        safe_name="fake",
        version="2.12.0",
        basefilename="fake.whl",
        sha2_digest=None,
        blake2_256_digest="local-blake2",
    )
    releases = {
        "2.12.0": [
            _release_entry(
                "fake.whl",
                sha256="index-sha256",
                blake2b="index-blake2",
            )
        ]
    }
    repo = _repo_with_releases(releases)

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.CONFLICT
    comparisons = {
        comparison.algorithm: comparison
        for comparison in result.entries[0].digest_comparisons
    }
    assert comparisons["sha256"].matches is None
    assert comparisons["blake2b"].matches is False
    assert comparisons["blake2b"].local_digest == "local-blake2"
    assert comparisons["blake2b"].index_digest == "index-blake2"


def test_precheck_bypasses_stale_cache_by_default(default_repo):
    """A fresh check ignores a stale entry already held in the global cache."""
    pkg = pretend.stub(
        safe_name="fake",
        version="0.1",
        basefilename="fake.whl",
        sha2_digest="local-digest",
        blake2_256_digest=None,
    )
    default_repo._releases_json_data = {
        "fake": {"0.1": [_release_entry("fake.whl", sha256="stale-digest")]}
    }
    fresh_releases = {
        "0.1": [_release_entry("fake.whl", sha256="local-digest")]
    }
    default_repo.session = pretend.stub(
        get=lambda url, headers: _json_response({"releases": fresh_releases})
    )

    result = default_repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.MATCH
    assert result.releases == fresh_releases
    # The global cache is left untouched by the bypassing pre-check.
    assert default_repo._releases_json_data["fake"]["0.1"][0]["digests"] == {
        "sha256": "stale-digest"
    }


def test_precheck_retry_does_not_reuse_expired_global_result(default_repo):
    """Each retry performs a new request instead of reusing cached data."""
    pkg = pretend.stub(
        safe_name="fake",
        version="0.1",
        basefilename="fake.whl",
        sha2_digest="local-digest",
        blake2_256_digest=None,
    )
    default_repo._releases_json_data = {
        "fake": {"0.1": [_release_entry("fake.whl", sha256="stale-digest")]}
    }
    responses = [
        _json_response(
            {"releases": {"0.1": [_release_entry("fake.whl", sha256=digest)]}}
        )
        for digest in ("first-fresh", "second-fresh")
    ]
    calls = []

    def get(url, headers):
        calls.append(url)
        return responses.pop(0)

    default_repo.session = pretend.stub(get=get)

    first = default_repo.precheck_package(pkg)
    second = default_repo.precheck_package(pkg)

    assert len(calls) == 2
    assert first.entries[0].digest_comparisons[0].index_digest == "first-fresh"
    assert second.entries[0].digest_comparisons[0].index_digest == "second-fresh"
    assert first.releases is not second.releases


def test_precheck_can_use_cache_when_requested(default_repo):
    """Passing bypass_cache=False reads and populates the shared cache."""
    pkg = pretend.stub(
        safe_name="fake",
        version="0.1",
        basefilename="fake.whl",
        sha2_digest="local-digest",
        blake2_256_digest=None,
    )
    fresh_releases = {
        "0.1": [_release_entry("fake.whl", sha256="local-digest")]
    }
    default_repo.session = pretend.stub(
        get=lambda url, headers: _json_response({"releases": fresh_releases})
    )

    result = default_repo.precheck_package(pkg, bypass_cache=False)

    assert result.status is repository.UploadPrecheckStatus.MATCH
    assert default_repo._releases_json_data["fake"] == fresh_releases

    default_repo.session = pretend.stub(
        get=pretend.raiser(AssertionError("cache should be used"))
    )
    cached_result = default_repo.precheck_package(pkg, bypass_cache=False)
    assert cached_result.status is repository.UploadPrecheckStatus.MATCH


def test_precheck_unsupported_repository_url():
    """Return a readable NOT_PRESENT status on unsupported indexes."""
    repo = repository.Repository(
        repository_url="https://bad.repo.com/legacy",
        username="username",
        password="password",
    )
    pkg = pretend.stub(basefilename="fake.whl")

    result = repo.precheck_package(pkg)

    assert result.status is repository.UploadPrecheckStatus.NOT_PRESENT
    assert result.entries == []
    assert result.releases == {}
    assert result.message


@pytest.mark.parametrize(
    "username, password, messages",
    [
        (None, None, ["username: <empty>", "password: <empty>"]),
        ("", "", ["username: <empty>", "password: <empty>"]),
        ("username", "password", ["username: username", "password: <hidden>"]),
    ],
)
def test_logs_username_and_password(username, password, messages, caplog):
    caplog.set_level(logging.INFO, "twine")

    repository.Repository(
        repository_url=utils.DEFAULT_REPOSITORY,
        username=username,
        password=password,
    )

    assert caplog.messages == messages
