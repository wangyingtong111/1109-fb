
from pathlib import Path
from zipfile import ZipFile

WHEEL_NAME = "package_name-1.0-py3-none-any.whl"
DIST_INFO = 'Package_Name-1.0.dist-info'


def metadata(summary):
    return (
        "Metadata-Version: 2.1\n"
        "Name: Package-Name\n"
        "Version: 1.0\n"
        f"Summary: {summary}\n"
    )


def write_wheel(destination, config_settings):
    settings = config_settings or {}
    scenario = settings.get("scenario", "mixed")
    wheel_path = Path(destination) / WHEEL_NAME

    with ZipFile(wheel_path, "w") as wheel:
        if scenario == "mixed":
            wheel.writestr(
                "another-8.dist-info/METADATA",
                "Name: another\nVersion: 8\n",
            )
            wheel.writestr("another-8.dist-info/extra.txt", "other\n")
            wheel.writestr(f"{DIST_INFO}/METADATA", metadata("original"))
            wheel.writestr(f"{DIST_INFO}/WHEEL", "Wheel-Version: 1.0\n")
            wheel.writestr(
                f"{DIST_INFO}/companion.txt", "original companion\n"
            )

        elif scenario == "conflict":
            first = (f"{DIST_INFO}/METADATA", metadata("first"))
            second = (f"{DIST_INFO}/METADATA", metadata("second"))
            entries = [first, second]
            if settings.get("order") == "reverse":
                entries.reverse()
            for member, content in entries:
                wheel.writestr(member, content)
            wheel.writestr(f"{DIST_INFO}/WHEEL", "Wheel-Version: 1.0\n")
            wheel.writestr(
                f"{DIST_INFO}/updated.txt", "updated companion\n"
            )

        elif scenario == "identity-mismatch":
            wheel.writestr(
                "Package_Name-2.0.dist-info/METADATA",
                "Metadata-Version: 2.1\n"
                "Name: Package-Name\n"
                "Version: 2.0\n",
            )
            wheel.writestr(
                "Package_Name-2.0.dist-info/other.txt", "unrelated\n"
            )

        elif scenario == "refresh":
            wheel.writestr(f"{DIST_INFO}/METADATA", metadata("refreshed"))
            wheel.writestr(f"{DIST_INFO}/WHEEL", "Wheel-Version: 1.0\n")
            wheel.writestr(
                f"{DIST_INFO}/new-companion.txt", "new companion\n"
            )

        elif scenario == "identical-duplicates":
            content = metadata("duplicated")
            wheel.writestr(f"{DIST_INFO}/METADATA", content)
            wheel.writestr(f"{DIST_INFO}/METADATA", content)
            wheel.writestr(
                f"{DIST_INFO}/companion.txt", "identical companion\n"
            )

    return wheel_path.name


def build_wheel(destination, config_settings=None, metadata_directory=None):
    return write_wheel(destination, config_settings)


def build_editable(destination, config_settings=None, metadata_directory=None):
    return write_wheel(destination, config_settings)
