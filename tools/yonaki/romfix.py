"""Finish and check the 夜鳴き鐘 ROM: size (from the header), header fields, vectors, internal checksum.

usage: python3 -I tools/yonaki/romfix.py ROM.sfc
"""
import sys
import pathlib
import hashlib


def finish(rom):
    h = 0x7FC0
    size = 1024 << rom[h + 0x17]
    mirrored_tail = len(rom) == 0x300000 and size == 0x400000
    assert len(rom) == size or mirrored_tail, f'size {len(rom)} (header says {size}; no 512-byte copier header)'
    assert rom[h:h + 21] == b'YONAKIGANE           ', rom[h:h + 21]
    assert rom[h + 0x15] == 0x30, 'map mode must be LoROM + FastROM ($30)'
    assert rom[h + 0x16] == 0x02, 'cartridge type must be ROM + RAM + battery ($02)'
    assert rom[h + 0x18] == 0x03, 'SRAM size byte must be $03 (8 KiB)'

    def checksum():
        # A 24-Mbit LoROM repeats the upper 8 Mbit to fill the 32-Mbit address space.
        return (sum(rom) + (sum(rom[0x200000:]) if mirrored_tail else 0)) & 0xFFFF

    rom[h + 0x1C:h + 0x20] = b'\xff\xff\x00\x00'
    s = checksum()
    rom[h + 0x1C:h + 0x20] = (s ^ 0xFFFF).to_bytes(2, 'little') + s.to_bytes(2, 'little')
    assert checksum() == s
    reset = int.from_bytes(rom[0x7FFC:0x7FFE], 'little')
    nmi = int.from_bytes(rom[0x7FEA:0x7FEC], 'little')
    assert 0x8000 <= reset < 0x10000 and 0x8000 <= nmi < 0x10000
    return s, reset, nmi


if __name__ == '__main__':
    p = pathlib.Path(sys.argv[1])
    rom = bytearray(p.read_bytes())
    s, reset, nmi = finish(rom)
    p.write_bytes(rom)
    print(f'{p}: {len(rom) // 1024} KiB, checksum {s:04X}, reset {reset:04X}, nmi {nmi:04X}, '
          f'sha256 {hashlib.sha256(rom).hexdigest()}')
