#!/usr/bin/env python3
"""
Keil memory dump -> dashboard JSON, exactly per claude/interface-contract.md.

In Keil's command window, after the program halts at the BKPT:

    SAVE out\\trace.hex 0x20000000, 0x20000900

then:

    python tools/trace2json.py out/trace.hex -o out/results.json

Nothing here recomputes a value the assembly produced. The raw NMEA text is
spliced back in by index from the log file, which is why the trace record
stays at 32 bytes.
"""

import argparse
import json
import os
import struct
import sys
from datetime import datetime, timezone

# ---- layout, mirrored from gps_defs.inc -------------------------------
FLAGS_ADDR, CONFIG_ADDR, TRIP_ADDR = 0x20000000, 0x20000004, 0x20000018
SELFTEST_ADDR = 0x20000060
ROUTE_ADDR = 0x20000070
TRACE_ADDR, REC_SIZE = 0x20000100, 32

FAIL_BITS = ["total_distance_km", "max_speed_kmh", "valid_count", "corrupted_count",
             "lines_processed", "geofence_exit_line", "speed_violation_line"]

FLAG_BITS = [("first_fix", 0), ("geofence_exit", 1), ("overspeed", 2),
             ("checksum_fail", 3), ("complete", 4)]
ST_VALID, ST_INFENCE, ST_SPDVIOL, ST_FIRSTFIX, ST_PARSED = 1, 2, 4, 8, 16


# ---- Intel hex --------------------------------------------------------

def parse_intel_hex(path):
    mem, upper = {}, 0
    with open(path) as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            if not line.startswith(":"):
                raise ValueError("%s:%d is not an Intel hex record" % (path, lineno))
            b = bytes.fromhex(line[1:])
            count, addr, rtype, data = b[0], (b[1] << 8) | b[2], b[3], b[4:4 + b[0]]
            if (sum(b) & 0xFF) != 0:
                raise ValueError("%s:%d checksum error" % (path, lineno))
            if rtype == 0x00:
                for i, v in enumerate(data):
                    mem[upper + addr + i] = v
            elif rtype == 0x04:
                upper = ((data[0] << 8) | data[1]) << 16
            elif rtype == 0x02:
                upper = ((data[0] << 8) | data[1]) << 4
            elif rtype == 0x01:
                break
    return mem


class Image:
    def __init__(self, mem):
        self.mem = mem

    def blob(self, addr, n):
        try:
            return bytes(self.mem[addr + i] for i in range(n))
        except KeyError:
            raise SystemExit(
                "dump does not cover 0x%08X..0x%08X - widen the SAVE range"
                % (addr, addr + n - 1))

    def u32(self, a):
        return struct.unpack("<I", self.blob(a, 4))[0]

    def u16(self, a):
        return struct.unpack("<H", self.blob(a, 2))[0]

    def f32(self, a):
        return struct.unpack("<f", self.blob(a, 4))[0]


# ---- decoding ---------------------------------------------------------

def decode(img, raw_lines):
    flags_word = img.u32(FLAGS_ADDR)
    flags = {name: bool(flags_word >> bit & 1) for name, bit in FLAG_BITS}

    cfg = {
        "center_lat": round(img.f32(CONFIG_ADDR + 0x00), 7),
        "center_lon": round(img.f32(CONFIG_ADDR + 0x04), 7),
        "radius_km": round(img.f32(CONFIG_ADDR + 0x08), 6),
    }
    speed_limit = round(img.f32(CONFIG_ADDR + 0x0C), 4)
    capacity = img.u32(CONFIG_ADDR + 0x10)

    lines_processed = img.u32(TRIP_ADDR + 0x10)
    summary = {
        "total_distance_km": round(img.f32(TRIP_ADDR + 0x00), 6),
        "max_speed_kmh": round(img.f32(TRIP_ADDR + 0x04), 4),
        "valid_count": img.u32(TRIP_ADDR + 0x08),
        "corrupted_count": img.u32(TRIP_ADDR + 0x0C),
        "lines_processed": lines_processed,
        "geofence_exit_line": img.u32(TRIP_ADDR + 0x14),
        "speed_violation_line": img.u32(TRIP_ADDR + 0x18),
        "flags": flags,
    }
    total_cycles = img.u32(TRIP_ADDR + 0x1C)

    verdict_word = img.u32(SELFTEST_ADDR + 0x00)
    fail_mask = img.u32(SELFTEST_ADDR + 0x04)
    on_target = {0x53534150: "PASS", 0x4C494146: "FAIL"}.get(verdict_word, "NOT_RUN")
    on_target_fields = [n for i, n in enumerate(FAIL_BITS) if fail_mask >> i & 1]

    records = []
    for i in range(min(lines_processed, capacity)):
        a = TRACE_ADDR + i * REC_SIZE
        index = img.u16(a + 0x00)
        if index == 0:
            break
        status = img.u16(a + 0x02)
        rec = {
            "index": index,
            "raw": raw_lines.get(index, ""),
            "valid": bool(status & ST_VALID),
            "parsed": bool(status & ST_PARSED),
            "lat": round(img.f32(a + 0x04), 7),
            "lon": round(img.f32(a + 0x08), 7),
            "speed_kmh": round(img.f32(a + 0x0C), 4),
            "segment_distance_km": round(img.f32(a + 0x10), 6),
            "cumulative_distance_km": round(img.f32(a + 0x14), 6),
            "inside_geofence": bool(status & ST_INFENCE),
            "speed_violation": bool(status & ST_SPDVIOL),
            "cycles": {
                "validate": img.u16(a + 0x18),
                "parse": img.u16(a + 0x1A),
                "haversine": img.u16(a + 0x1C),
                "total": img.u16(a + 0x1E),
            },
        }
        records.append(rec)

    return (cfg, speed_limit, summary, total_cycles, records,
            on_target, on_target_fields)


def compare(summary, ref, tol):
    """self_test is a comparison, never a computation of the displayed values."""
    if not ref:
        return "NOT_RUN", []
    fails = []
    rs = ref["summary"]
    if abs(summary["total_distance_km"] - rs["total_distance_km"]) > tol["distance_km"]:
        fails.append("total_distance_km")
    if abs(summary["max_speed_kmh"] - rs["max_speed_kmh"]) > tol["speed_kmh"]:
        fails.append("max_speed_kmh")
    for k in ("valid_count", "corrupted_count", "lines_processed",
              "geofence_exit_line", "speed_violation_line"):
        if summary[k] != rs[k]:
            fails.append(k)
    return ("PASS" if not fails else "FAIL"), fails


def main():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("hexfile", help="Intel hex produced by the Keil SAVE command")
    ap.add_argument("-o", "--out", default=os.path.join(here, "out", "results.json"))
    ap.add_argument("--log", default=None,
                    help="NMEA log to splice raw sentences from; defaults to "
                         "the source_log named in reference.json")
    ap.add_argument("--reference", default=os.path.join(here, "out", "reference.json"))
    ap.add_argument("--cycles", default=os.path.join(here, "out", "cycles.csv"),
                    help="optional CSV of cycle counts measured in the Keil debugger; "
                         "the simulator gives the program no DWT counter, so per-stage "
                         "figures come from the 'states' variable at breakpoints")
    ap.add_argument("--mode", choices=["assembly", "demo"], default="assembly",
                    help="'demo' marks the output as synthetic; the dashboard "
                         "banners it and will not merge it with assembly results")
    args = ap.parse_args()

    if args.log is None:
        args.log = os.path.join(here, "out", "route_01.nmea")
        rp = os.path.join(here, "out", "reference.json")
        if os.path.exists(rp):
            with open(rp) as f:
                nm = json.load(f).get("source_log")
            if nm:
                args.log = os.path.join(here, "out", nm)

    raw_lines = {}
    if os.path.exists(args.log):
        with open(args.log) as f:
            for i, line in enumerate(f, 1):
                raw_lines[i] = line.rstrip("\r\n")

    ref = None
    if os.path.exists(args.reference):
        with open(args.reference) as f:
            ref = json.load(f)

    cycles_csv, cycles_src = {}, "on_target"
    if os.path.exists(args.cycles):
        with open(args.cycles) as f:
            for line in f:
                line = line.split("#")[0].strip()
                if not line or line.lower().startswith("stage"):
                    continue
                name, _, val = line.partition(",")
                try:
                    cycles_csv[name.strip()] = int(float(val))
                except ValueError:
                    pass
        if cycles_csv:
            cycles_src = "debugger_states"

    img = Image(parse_intel_hex(args.hexfile))

    dump_fp = img.u32(ROUTE_ADDR + 0x00)
    dump_name = img.blob(ROUTE_ADDR + 0x04, 12).split(b"\0")[0].decode("ascii", "replace")
    if ref and ref.get("fingerprint"):
        want_fp = int(ref["fingerprint"], 16)
        if dump_fp != want_fp:
            raise SystemExit(
                "\nStale dump.\n"
                "  the dump was produced from route '%s' (fingerprint 0x%08X)\n"
                "  reference.json describes route '%s' (fingerprint 0x%08X)\n\n"
                "The generator rewrote asm/gps_log.s after this dump was taken, or the\n"
                "dump was taken before the last rebuild. Fix it by doing one of:\n"
                "  - rebuild in Keil, run, and SAVE again   (keeps the current route), or\n"
                "  - python tools/gps_gen.py --route %s     (goes back to the dumped one)\n"
                % (dump_name or "?", dump_fp, ref.get("route", "?"), want_fp,
                   dump_name or "<route>"))
    (cfg, speed_limit, summary, total_cycles, records,
     on_target, on_target_fields) = decode(img, raw_lines)

    if cycles_csv:
        for rec in records:
            for stage in ("validate", "parse", "haversine"):
                if stage in cycles_csv and rec["valid"]:
                    rec["cycles"][stage] = cycles_csv[stage]
            rec["cycles"]["total"] = sum(rec["cycles"][k]
                                         for k in ("validate", "parse", "haversine"))
        total_cycles = cycles_csv.get("total_run", total_cycles)

    tol = (ref or {}).get("tolerances", {"distance_km": 0.01, "speed_kmh": 0.05})
    verdict, fails = compare(summary, ref, tol)

    doc = {
        "mode": args.mode,
        "meta": {
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source_log": os.path.basename(args.log),
            "route": dump_name or (ref or {}).get("route"),
            "fingerprint": "0x%08X" % dump_fp,
            "route_title": (ref or {}).get("title"),
            "source_dump": os.path.basename(args.hexfile),
            "speed_limit_kmh": speed_limit,
            "geofence": cfg,
        },
        "summary": summary,
        "records": records,
        "verification": {
            "self_test": verdict,
            "mismatched_fields": fails,
            "on_target_self_test": on_target,
            "on_target_mismatched_fields": on_target_fields,
            "total_cycles": total_cycles,
            "cycles_source": cycles_src,
            "reference": (ref or {}).get("summary"),
            "tolerances": tol,
        },
    }

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(doc, f, indent=2)

    print("mode             : %s" % args.mode)
    print("route            : %s  (fingerprint 0x%08X)" % (dump_name or "?", dump_fp))
    print("records decoded  : %d" % len(records))
    print("lines/valid/bad  : %d / %d / %d" % (summary["lines_processed"],
                                               summary["valid_count"],
                                               summary["corrupted_count"]))
    print("distance / max   : %.4f km / %.2f km/h" % (summary["total_distance_km"],
                                                      summary["max_speed_kmh"]))
    print("geofence / speed : line %d / line %d" % (summary["geofence_exit_line"],
                                                    summary["speed_violation_line"]))
    print("total cycles     : %d  (%s)" % (total_cycles, cycles_src))
    print("self test (host) : %s%s" % (verdict,
                                       (" " + ", ".join(fails)) if fails else ""))
    print("self test (chip) : %s%s" % (on_target,
                                       (" " + ", ".join(on_target_fields))
                                       if on_target_fields else ""))
    print("wrote %s" % args.out)


if __name__ == "__main__":
    sys.exit(main())
