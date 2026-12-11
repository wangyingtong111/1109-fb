#-------------------------------------------------------------------------------
# elftools example: elf_physical_loadmap.py
#
# Physical load placement mapping.
#
# On embedded targets the physical address at which a firmware segment ends up
# can differ from the p_paddr declared in its program header, and may change
# between board types or boots. The loader reports the real destination of
# each segment in a per-boot "load record". This example feeds two such
# records for the same ELF into LoadMap/LoadSession and answers physical
# address queries: which declared segment, file offset and virtual range a
# sampled physical address belongs to. It also shows how overlapping ranges
# and incomplete records keep all still-possible attributions instead of
# guessing.
#
# Eli Bendersky (eliben@gmail.com)
# This code is in the public domain
#-------------------------------------------------------------------------------
import sys

from elftools.elf.elffile import ELFFile
from elftools.elf.loadmap import LoadSession


def process_file(filename):
    print('Processing file:', filename)
    with open(filename, 'rb') as f:
        elffile = ELFFile(f)

        # One session holds an independent map per local boot. The records
        # below are positional and follow the file's PT_LOAD order; each
        # entry is the physical start the loader actually used.
        session = LoadSession(elffile)
        boot_a = session.add_boot('bootA', [0x410000, 0x620e18])
        session.add_boot('bootB', [0x420000, 0x630e18])

        print('Boot A load map (complete={}):'.format(boot_a.complete))
        for placement in boot_a.placements:
            print('  segment {}: physical [{:#x}..{:#x}) '
                  '<- file offset {:#x}, vaddr {:#x}'.format(
                      placement.segment_index,
                      placement.physical_start,
                      placement.physical_end,
                      placement.source_offset,
                      placement.vaddr))

        # A short sampling window inside the first segment.
        sample_address = 0x410010
        print('Querying physical address {:#x} in every boot:'.format(
            sample_address))
        for label, attributions in session.lookup_physical(
                sample_address).items():
            for attr in attributions:
                print('  {}: segment {}, file offset {:#x}, vaddr {:#x}, '
                      'evidence={}'.format(
                          label, attr.segment_index,
                          attr.file_offset if attr.file_offset is not None
                          else -1,
                          attr.vaddr, attr.evidence))

        # An address in the alignment gap between the two destinations is not
        # attributed to any segment.
        gap_address = 0x500000
        print('Gap address {:#x} attributions: {}'.format(
            gap_address, boot_a.lookup_physical(gap_address)))

        # Overlapping destinations are legal: both attributions are retained
        # and marked ambiguous rather than one being silently picked.
        overlapping = session.add_boot(
            'overlap',
            {2: (0x700000, 0x100), 3: (0x700080, 0x100)})
        ambiguous = overlapping.lookup_physical(0x700090)
        print('Overlapping address has {} candidates:'.format(len(ambiguous)))
        for attr in ambiguous:
            print('  segment {} at file offset {:#x} ({})'.format(
                attr.segment_index, attr.file_offset, attr.evidence))

        # Reading through a map only touches the file bytes behind the
        # requested physical window.
        print('Bytes at {:#x}: {}'.format(
            0x410000, boot_a.read_physical(0x410000, 4).hex()))

        # The classic virtual-address query remains available unchanged.
        print('Virtual 0x400010 -> file offsets:',
              [hex(off) for off in elffile.address_offsets(0x400010)])


if __name__ == '__main__':
    if sys.argv[1] == '--test':
        for filename in sys.argv[2:]:
            process_file(filename)
