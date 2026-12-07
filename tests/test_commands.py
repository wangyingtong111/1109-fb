import os

import pytest

from tests import helpers
from twine import commands
from twine import exceptions


def test_ensure_wheel_files_uploaded_first():
    files = commands._group_wheel_files_first(
        ["twine/foo.py", "twine/first.whl", "twine/bar.py", "twine/second.whl"]
    )
    expected = [
        "twine/first.whl",
        "twine/second.whl",
        "twine/foo.py",
        "twine/bar.py",
    ]
    assert expected == files


def test_ensure_if_no_wheel_files():
    files = commands._group_wheel_files_first(["twine/foo.py", "twine/bar.py"])
    expected = ["twine/foo.py", "twine/bar.py"]
    assert expected == files


def test_find_dists_expands_globs():
    files = sorted(commands._find_dists(["twine/__*.py"]))
    expected = [
        os.path.join("twine", "__init__.py"),
        os.path.join("twine", "__main__.py"),
    ]
    assert expected == files


def test_find_dists_errors_on_invalid_globs():
    with pytest.raises(exceptions.InvalidDistribution):
        commands._find_dists(["twine/*.rb"])


def test_find_dists_handles_real_files():
    expected = [
        "twine/__init__.py",
        "twine/__main__.py",
        "twine/cli.py",
        "twine/utils.py",
        "twine/wheel.py",
    ]
    files = commands._find_dists(expected)
    assert expected == files


def test_split_inputs():
    """Split inputs into dists, signatures, and attestations."""
    inputs = [
        helpers.WHEEL_FIXTURE,
        helpers.WHEEL_FIXTURE + ".asc",
        helpers.WHEEL_FIXTURE + ".build.attestation",
        helpers.WHEEL_FIXTURE + ".publish.attestation",
        helpers.SDIST_FIXTURE,
        helpers.SDIST_FIXTURE + ".asc",
        helpers.NEW_WHEEL_FIXTURE,
        helpers.NEW_WHEEL_FIXTURE + ".frob.attestation",
        helpers.NEW_SDIST_FIXTURE,
    ]

    inputs = commands._split_inputs(inputs)

    assert inputs.dists == [
        helpers.WHEEL_FIXTURE,
        helpers.SDIST_FIXTURE,
        helpers.NEW_WHEEL_FIXTURE,
        helpers.NEW_SDIST_FIXTURE,
    ]

    expected_signatures = {
        os.path.basename(dist) + ".asc": dist + ".asc"
        for dist in [helpers.WHEEL_FIXTURE, helpers.SDIST_FIXTURE]
    }
    assert inputs.signatures == expected_signatures

    assert inputs.attestations_by_dist == {
        helpers.WHEEL_FIXTURE: [
            helpers.WHEEL_FIXTURE + ".build.attestation",
            helpers.WHEEL_FIXTURE + ".publish.attestation",
        ],
        helpers.SDIST_FIXTURE: [],
        helpers.NEW_WHEEL_FIXTURE: [helpers.NEW_WHEEL_FIXTURE + ".frob.attestation"],
        helpers.NEW_SDIST_FIXTURE: [],
    }


def test_split_inputs_attributes_same_named_attestations_by_digest(tmp_path):
    """Attribute attestations for same-named dists by declared digest."""
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()

    left_wheel = helpers.build_wheel(left, files={"example/__init__.py": "left"})
    right_wheel = helpers.build_wheel(right, files={"example/__init__.py": "right"})
    assert left_wheel.name == right_wheel.name

    left_attestation = helpers.build_attestation(
        left, left_wheel.name, helpers.sha256(left_wheel)
    )
    right_attestation = helpers.build_attestation(
        right, right_wheel.name, helpers.sha256(right_wheel)
    )

    # Mix the four paths together; each dist gets only its own attestation.
    inputs = commands._split_inputs(
        [
            str(right_attestation),
            str(left_wheel),
            str(right_wheel),
            str(left_attestation),
        ]
    )

    assert inputs.attestations_by_dist == {
        str(left_wheel): [str(left_attestation)],
        str(right_wheel): [str(right_attestation)],
    }


def test_split_inputs_rejects_misattributed_attestation(tmp_path):
    """Reject an attestation vouching for a different same-named dist."""
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()

    left_wheel = helpers.build_wheel(left, files={"example/__init__.py": "left"})
    right_wheel = helpers.build_wheel(right, files={"example/__init__.py": "right"})

    # The left attestation declares the right dist's digest.
    left_attestation = helpers.build_attestation(
        left, left_wheel.name, helpers.sha256(right_wheel)
    )
    right_attestation = helpers.build_attestation(
        right, right_wheel.name, helpers.sha256(right_wheel)
    )

    with pytest.raises(exceptions.InvalidDistribution) as err:
        commands._split_inputs(
            [
                str(left_wheel),
                str(right_wheel),
                str(left_attestation),
                str(right_attestation),
            ]
        )

    # The error names the conflicting sidecar and artifact.
    assert str(left_attestation) in err.value.args[0]
    assert str(left_wheel) in err.value.args[0]


def test_split_inputs_rejects_attestation_matching_no_dist(tmp_path):
    """Reject an attestation whose digest matches no same-named dist."""
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()

    left_wheel = helpers.build_wheel(left, files={"example/__init__.py": "left"})
    right_wheel = helpers.build_wheel(right, files={"example/__init__.py": "right"})

    foreign_attestation = helpers.build_attestation(left, left_wheel.name, "0" * 64)

    with pytest.raises(exceptions.InvalidDistribution) as err:
        commands._split_inputs(
            [str(left_wheel), str(right_wheel), str(foreign_attestation)]
        )

    assert str(foreign_attestation) in err.value.args[0]
    assert str(left_wheel) in err.value.args[0]
    assert str(right_wheel) in err.value.args[0]
