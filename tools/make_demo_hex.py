#!/usr/bin/env python3
"""
Build a synthetic memory image in the contract's layout, as Intel hex.

Two uses, both legitimate:
  * it is the test harness for trace2json.py, before any assembly exists;
  * it feeds the dashboard's clearly-labelled demo mode.

It is NOT a stand-in for the assembly. Anything it produces must be converted
with  --mode demo  so the dashboard banners it and refuses to merge it with
real assembly results.
"""
import json, os, struct, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE, END = 0x20000000, 0x20000900
TRACE_ADDR, REC_SIZE = 0x20000100, 32


def intel_hex(base, data):
    out, upper = [], None
    for off in range(0, len(data), 16):
        addr = base + off
        hi = (addr >> 16) & 0xFFFF
        if hi != upper:
            rec = bytes([2, 0, 0, 4, hi >> 8, hi & 0xFF])
            out.append(":" + (rec + bytes([(-sum(rec)) & 0xFF])).hex().upper())
            upper = hi
        chunk = data[off:off + 16]
        rec = bytes([len(chunk), (addr >> 8) & 0xFF, addr & 0xFF, 0]) + chunk
        out.append(":" + (rec + bytes([(-sum(rec)) & 0xFF])).hex().upper())
    out.append(":00000001FF")
    return "\n".join(out) + "\n"


def main():
    ref = json.load(open(os.path.join(HERE, "out", "reference.json")))
    cfg, s, recs = ref["config"], ref["summary"], ref["records"]
    m = bytearray(END - BASE)

    def put(addr, fmt, *v):
        struct.pack_into(fmt, m, addr - BASE, *v)

    flags = (1 << 0) | (1 << 4)
    if s["geofence_exit_line"]:   flags |= 1 << 1
    if s["speed_violation_line"]: flags |= 1 << 2
    if s["corrupted_count"]:      flags |= 1 << 3
    put(0x20000000, "<I", flags)

    g = cfg["geofence"]
    put(0x20000004, "<ffffI", g["center_lat"], g["center_lon"],
        g["radius_km"], cfg["speed_limit_kmh"], 64)

    put(0x20000018, "<ffIIIIII",
        s["total_distance_km"], s["max_speed_kmh"],
        s["valid_count"], s["corrupted_count"], s["lines_processed"],
        s["geofence_exit_line"], s["speed_violation_line"], 128000)

    fp = int(ref.get("fingerprint", "0x0"), 16)
    put(0x20000070, "<I", fp)
    nm = (ref.get("route", "demo")[:11] + "\0" * 12)[:12].encode()
    m[0x20000074 - BASE:0x20000074 - BASE + 12] = nm

    for i, r in enumerate(recs):
        a = TRACE_ADDR + i * REC_SIZE
        st = 0
        if r["valid"]:            st |= 1
        if r["inside_geofence"]:  st |= 2
        if r["speed_violation"]:  st |= 4
        if i == 0:                st |= 8
        put(a, "<HHfffff", r["index"], st, r["lat"], r["lon"],
            r["speed_kmh"], r["segment_distance_km"],
            r["cumulative_distance_km"])
        put(a + 0x18, "<HHHH", 180, 640, 410, 1290)

    path = os.path.join(HERE, "out", "demo_trace.hex")
    open(path, "w").write(intel_hex(BASE, bytes(m)))
    print("wrote %s  (%d records)" % (path, len(recs)))


if __name__ == "__main__":
    sys.exit(main())
