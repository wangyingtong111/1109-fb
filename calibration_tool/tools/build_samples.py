"""Generate the two calibration firmware ELFs from the sample data sets."""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from calibration_tool.firmware.firmware_spec import build_image
from calibration_tool.firmware.sample_data import all_samples, board_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=os.path.join(ROOT, "calibration_tool", "elf"),
        help="directory for the generated ELFs and layout metadata",
    )
    args = parser.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)

    manifest = {}
    for sample in all_samples():
        elf_path = os.path.join(args.out_dir, f"{sample['name']}.elf")
        info = build_image(sample["blob"], board_rows(), elf_path)
        manifest[sample["name"]] = {
            "elf": os.path.relpath(elf_path, ROOT),
            "layout": info,
            "expected": sample["expected"],
        }
        print(f"built {elf_path}")

    manifest_path = os.path.join(args.out_dir, "sample_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
    print(f"wrote {manifest_path}")


if __name__ == "__main__":
    main()
