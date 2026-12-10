"""Quick pyelftools inspection helper for a generated firmware ELF."""
import sys

from elftools.elf.elffile import ELFFile


def main(path):
    with open(path, "rb") as handle:
        elf = ELFFile(handle)
        print(
            f"class={elf.elfclass} little_endian={elf.little_endian} "
            f"machine={elf.header['e_machine']} "
            f"entry={elf.header['e_entry']:#x}"
        )
        for section in elf.iter_sections():
            print(
                f"{section.name:10} addr={section['sh_addr']:#08x} "
                f"off={section['sh_offset']:#06x} size={section['sh_size']}"
            )
        for segment in elf.iter_segments():
            print(
                "SEG",
                segment["p_type"],
                hex(segment["p_vaddr"]),
                "filesz",
                segment["p_filesz"],
            )


if __name__ == "__main__":
    main(sys.argv[1])
