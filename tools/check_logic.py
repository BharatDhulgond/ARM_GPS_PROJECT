#!/usr/bin/env python3
"""
Line-for-line transliteration of checksum_validate / hex2nib / next_line
from gps_nmea.s, run against the generated log. Catches control-flow and
boundary bugs before the code reaches Keil. Not a substitute for running
the real thing on the simulator.
"""
import os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CH_DOLLAR, CH_STAR, CH_CR, CH_LF = 0x24, 0x2A, 0x0D, 0x0A


def active_log(here):
    """The log the current reference.json was built from."""
    ref = os.path.join(here, "out", "reference.json")
    if os.path.exists(ref):
        import json as _j
        name = _j.load(open(ref)).get("source_log")
        if name:
            return os.path.join(here, "out", name)
    return os.path.join(here, "out", "route_01.nmea")



def hex2nib(c):
    if c < ord('0'):  return 0xFF
    if c <= ord('9'): return c - ord('0')
    if c < ord('A'):  return 0xFF
    if c <= ord('F'): return c - 0x37
    if c < ord('a'):  return 0xFF
    if c <= ord('f'): return c - 0x57
    return 0xFF


def checksum_validate(mem, base, length):
    if length < 5:
        return 0
    if mem[base] != CH_DOLLAR:
        return 0
    r2 = 0          # running XOR
    r3 = 1          # cursor
    while True:
        if r3 >= length:
            return 0
        r6 = mem[base + r3]
        if r6 == CH_STAR:
            break
        r2 ^= r6
        r3 += 1
    r3 += 1
    r7 = r3 + 1
    if r7 >= length:
        return 0
    n = hex2nib(mem[base + r3])
    if n == 0xFF:
        return 0
    r6 = (n << 4) & 0xFF
    n = hex2nib(mem[base + r7])
    if n == 0xFF:
        return 0
    r6 |= n
    return 1 if r6 == r2 else 0


def next_line(mem, cursor):
    """returns (ptr, length, found, new_cursor)"""
    if mem[cursor] == 0:
        return (cursor, 0, 0, cursor)
    r0 = cursor
    r1 = 0
    while True:
        r2 = mem[r0 + r1]
        if r2 == 0 or r2 == CH_LF:
            break
        r1 += 1
    r3 = r0 + r1
    if r2 == CH_LF:
        r3 += 1
    if r1 != 0 and mem[r0 + r1 - 1] == CH_CR:
        r1 -= 1
    return (r0, r1, 1, r3)


def main():
    raw = open(active_log(HERE), "rb").read()
    mem = bytearray(raw) + b"\x00"      # sentinel, exactly as the DCB block ends

    cursor = 0
    idx = 0
    valid = bad = 0
    verdicts = []
    while True:
        ptr, length, found, cursor = next_line(mem, cursor)
        if not found:
            break
        idx += 1
        v = checksum_validate(mem, ptr, length)
        verdicts.append((idx, v))
        if v:
            valid += 1
        else:
            bad += 1

    print("lines processed  : %d" % idx)
    print("valid            : %d" % valid)
    print("corrupted        : %d" % bad)
    print("rejected indices : %s" % [i for i, v in verdicts if not v])

    # --- cross-check against an independent implementation -------------
    expected_bad = []
    for i, line in enumerate(raw.decode().splitlines(), 1):
        if "*" not in line or not line.startswith("$"):
            expected_bad.append(i); continue
        body, cs = line[1:line.index("*")], line[line.index("*") + 1:]
        x = 0
        for ch in body:
            x ^= ord(ch)
        try:
            ok = int(cs[:2], 16) == x
        except ValueError:
            ok = False
        if not ok:
            expected_bad.append(i)

    got_bad = [i for i, v in verdicts if not v]
    ok = (idx > 0) and (got_bad == expected_bad)
    print("")
    print("expected rejects : %s" % expected_bad)
    print("RESULT           : %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
