import pytest

from pyproject_hooks import BuildBackendHookCaller, MetadataExtractionError


DIST_INFO = "Package_Name-1.0.dist-info"

BACKEND_CODE = f'''
from pathlib import Path
from zipfile import ZipFile

WHEEL_NAME = "package_name-1.0-py3-none-any.whl"
DIST_INFO = {DIST_INFO!r}


def metadata(summary):
    return (
        "Metadata-Version: 2.1\\n"
        "Name: Package-Name\\n"
        "Version: 1.0\\n"
        f"Summary: {{summary}}\\n"
    )


def write_wheel(destination, config_settings):
    settings = config_settings or {{}}
    scenario = settings.get("scenario", "mixed")
    wheel_path = Path(destination) / WHEEL_NAME

    with ZipFile(wheel_path, "w") as wheel:
        if scenario == "mixed":
            wheel.writestr(
                "another-8.dist-info/METADATA",
                "Name: another\\nVersion: 8\\n",
            )
            wheel.writestr("another-8.dist-info/extra.txt", "other\\n")
            wheel.writestr(f"{{DIST_INFO}}/METADATA", metadata("original"))
            wheel.writestr(f"{{DIST_INFO}}/WHEEL", "Wheel-Version: 1.0\\n")
            wheel.writestr(
                f"{{DIST_INFO}}/companion.txt", "original companion\\n"
            )

        elif scenario == "conflict":
            first = (f"{{DIST_INFO}}/METADATA", metadata("first"))
            second = (f"{{DIST_INFO}}/METADATA", metadata("second"))
            entries = [first, second]
            if settings.get("order") == "reverse":
                entries.reverse()
            for member, content in entries:
                wheel.writestr(member, content)
            wheel.writestr(f"{{DIST_INFO}}/WHEEL", "Wheel-Version: 1.0\\n")
            wheel.writestr(
                f"{{DIST_INFO}}/updated.txt", "updated companion\\n"
            )

        elif scenario == "identity-mismatch":
            wheel.writestr(
                "Package_Name-2.0.dist-info/METADATA",
                "Metadata-Version: 2.1\\n"
                "Name: Package-Name\\n"
                "Version: 2.0\\n",
            )
            wheel.writestr(
                "Package_Name-2.0.dist-info/other.txt", "unrelated\\n"
            )

        elif scenario == "refresh":
            wheel.writestr(f"{{DIST_INFO}}/METADATA", metadata("refreshed"))
            wheel.writestr(f"{{DIST_INFO}}/WHEEL", "Wheel-Version: 1.0\\n")
            wheel.writestr(
                f"{{DIST_INFO}}/new-companion.txt", "new companion\\n"
            )

        elif scenario == "identical-duplicates":
            content = metadata("duplicated")
            wheel.writestr(f"{{DIST_INFO}}/METADATA", content)
            wheel.writestr(f"{{DIST_INFO}}/METADATA", content)
            wheel.writestr(
                f"{{DIST_INFO}}/companion.txt", "identical companion\\n"
            )

    return wheel_path.name


def build_wheel(destination, config_settings=None, metadata_directory=None):
    return write_wheel(destination, config_settings)


def build_editable(destination, config_settings=None, metadata_directory=None):
    return write_wheel(destination, config_settings)
'''


@pytest.fixture
def project(tmp_path):
    (tmp_path / "backend.py").write_text(BACKEND_CODE, encoding="utf-8")
    return tmp_path


def get_caller(project):
    return BuildBackendHookCaller(str(project), "backend", backend_path=["."])


def metadata_tree(metadata_directory, dist_info):
    root = metadata_directory / dist_info
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize(
    "prepare_method",
    [
        "prepare_metadata_for_build_wheel",
        "prepare_metadata_for_build_editable",
    ],
)
def test_wheel_metadata_selection_conflict_and_replacement(
    project, prepare_method
):
    caller = get_caller(project)
    metadata_directory = project / "metadata"
    metadata_directory.mkdir()
    prepare = getattr(caller, prepare_method)

    selected = prepare(str(metadata_directory), {"scenario": "mixed"})

    assert selected == DIST_INFO
    first_tree = metadata_tree(metadata_directory, DIST_INFO)
    assert first_tree["METADATA"].decode("utf-8").endswith(
        "Summary: original\n"
    )
    assert first_tree["companion.txt"] == b"original companion\n"
    assert not (metadata_directory / "another-8.dist-info").exists()
    assert sorted(path.name for path in metadata_directory.glob("*.dist-info")) == [
        DIST_INFO
    ]

    for order in ("forward", "reverse"):
        with pytest.raises(MetadataExtractionError) as exc_info:
            prepare(
                str(metadata_directory),
                {"scenario": "conflict", "order": order},
            )

        error = exc_info.value
        assert error.directory == DIST_INFO
        assert error.member == "METADATA"
        assert DIST_INFO in str(error)
        assert "METADATA" in str(error)
        assert metadata_tree(metadata_directory, DIST_INFO) == first_tree
        assert not (metadata_directory / DIST_INFO / "updated.txt").exists()

    assert not list(metadata_directory.glob(".pyproject-hooks-metadata-*"))

    refreshed = prepare(str(metadata_directory), {"scenario": "refresh"})

    assert refreshed == DIST_INFO
    refreshed_tree = metadata_tree(metadata_directory, DIST_INFO)
    assert set(refreshed_tree) == {
        "METADATA",
        "WHEEL",
        "new-companion.txt",
    }
    assert b"Summary: refreshed\n" in refreshed_tree["METADATA"]
    assert "companion.txt" not in refreshed_tree
    assert not (metadata_directory / DIST_INFO / "companion.txt").exists()


def test_identity_mismatch_is_rejected_without_changing_previous(project):
    caller = get_caller(project)
    metadata_directory = project / "metadata"
    metadata_directory.mkdir()

    selected = caller.prepare_metadata_for_build_wheel(
        str(metadata_directory), {"scenario": "mixed"}
    )
    first_tree = metadata_tree(metadata_directory, selected)

    with pytest.raises(MetadataExtractionError, match="No .dist-info directory"):
        caller.prepare_metadata_for_build_wheel(
            str(metadata_directory), {"scenario": "identity-mismatch"}
        )

    assert metadata_tree(metadata_directory, selected) == first_tree
    assert not (metadata_directory / "Package_Name-2.0.dist-info").exists()
    assert sorted(path.name for path in metadata_directory.glob("*.dist-info")) == [
        DIST_INFO
    ]


def test_identical_duplicate_members_are_collapsed(project):
    caller = get_caller(project)
    metadata_directory = project / "metadata"
    metadata_directory.mkdir()

    with pytest.warns(UserWarning, match="Duplicate name"):
        selected = caller.prepare_metadata_for_build_wheel(
            str(metadata_directory), {"scenario": "identical-duplicates"}
        )

    assert selected == DIST_INFO
    tree = metadata_tree(metadata_directory, DIST_INFO)
    assert tree["METADATA"] == (
        "Metadata-Version: 2.1\n"
        "Name: Package-Name\n"
        "Version: 1.0\n"
        "Summary: duplicated\n"
    ).encode("utf-8")
    assert tree["companion.txt"] == b"identical companion\n"


def test_existing_metadata_hook_result_is_passed_through(tmp_path):
    backend_code = '''
from pathlib import Path


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    dist_info = Path(metadata_directory) / "hook-only-2.0.dist-info"
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Name: hook-only\\nVersion: 2.0\\n", encoding="utf-8"
    )
    return dist_info.name


prepare_metadata_for_build_editable = prepare_metadata_for_build_wheel


def build_wheel(destination, config_settings=None, metadata_directory=None):
    raise AssertionError("metadata hook should be used directly")


build_editable = build_wheel
'''
    (tmp_path / "backend.py").write_text(backend_code, encoding="utf-8")
    caller = BuildBackendHookCaller(str(tmp_path), "backend", backend_path=["."])
    wheel_metadata = tmp_path / "wheel-metadata"
    editable_metadata = tmp_path / "editable-metadata"
    wheel_metadata.mkdir()
    editable_metadata.mkdir()

    wheel_result = caller.prepare_metadata_for_build_wheel(
        str(wheel_metadata), {}
    )
    editable_result = caller.prepare_metadata_for_build_editable(
        str(editable_metadata), {}
    )

    assert wheel_result == "hook-only-2.0.dist-info"
    assert editable_result == "hook-only-2.0.dist-info"
    assert (
        wheel_metadata / wheel_result / "METADATA"
    ).read_text(encoding="utf-8") == "Name: hook-only\nVersion: 2.0\n"
    assert (
        editable_metadata / editable_result / "METADATA"
    ).read_text(encoding="utf-8") == "Name: hook-only\nVersion: 2.0\n"
