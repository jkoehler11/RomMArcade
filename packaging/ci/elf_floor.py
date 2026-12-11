#!/usr/bin/env python3
"""Measure the glibc (GLIBC_x.y) floor a squashfs payload requires to run.

Only "Version needs" entries count: a library's own "Version definitions" section
names versions it *exports*, which says nothing about what it needs to load.

Usage: elf_floor.py <payload-root> --arch x86_64|aarch64 [--max-above 2.35]
                     [--json out.json] [--self-test]

`--arch` is the artifact's own architecture, not the host's, and it is required:
each payload ships a core for the other CPU as well (the aarch64 AppImage carries
an x86-64 `native/libemulibrary.so` needing GLIBC_2.38), so an unfiltered scan
reports the foreign file's floor as if it were the payload's.

Exit codes: 0 measured within --max-above (or no gate given); 1 the floor exceeds
--max-above; 2 nothing was measured — no ELF at all, or none of `--arch`. A scan
over nothing is not a pass.
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys

# e_machine values, from /usr/include/elf.h. 0x03 is EM_386, not x86_64: a
# 32-bit ELF labelled x86_64 would sail through an x86_64 filter.
EM = {0x03: "i386", 0x3E: "x86_64", 0xB7: "aarch64", 0x28: "arm", 0xF3: "riscv64", 0x08: "mips"}
ARCH_ALIAS = {"x86_64": {"x86_64"}, "aarch64": {"aarch64"}, "arm64": {"aarch64"}}
NEED = re.compile(r"Name:\s*(GLIBC_[0-9.]+)")


def elf_machine(path):
    with open(path, "rb") as fh:
        hdr = fh.read(20)
    if len(hdr) < 20 or hdr[:4] != b"\x7fELF":
        return None
    if hdr[5] == 1:      # EI_DATA little endian
        machine = struct.unpack_from("<H", hdr, 18)[0]
    elif hdr[5] == 2:
        machine = struct.unpack_from(">H", hdr, 18)[0]
    else:
        return None
    return machine


def glibc_needs(path):
    try:
        out = subprocess.run(["readelf", "--version-info", "-W", path],
                             capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None, "readelf timeout"
    if out.returncode != 0:
        return None, (out.stderr or "").strip().splitlines()[:1]
    versions, in_needs = set(), False
    for line in out.stdout.splitlines():
        if "Version needs section" in line:
            in_needs = True
            continue
        if "Version definition section" in line or "No version information found" in line:
            in_needs = False
            continue
        if in_needs:
            m = NEED.search(line)
            if m:
                versions.add(m.group(1))
    return versions, None


def key(v):
    """`GLIBC_2.35` or `2.35` -> (2, 35). The flag the gate passes is the bare
    number, so refusing the prefix-less form turns the gate into an IndexError."""
    text = str(v).strip()
    if "_" in text:
        text = text.split("_", 1)[1]
    parts = [part for part in text.split(".") if part != ""]
    # A malformed threshold must not become a vacuous comparison: () sorts below
    # every real version, so an empty --max-above would gate nothing.
    if len(parts) < 2:
        raise ValueError("not a GLIBC version: %r" % v)
    return tuple(int(part) for part in parts)


def self_test():
    """The two ways this tool was wrong when a gate first used it: a version
    argument without the GLIBC_ prefix raised IndexError, and e_machine 0x03
    (EM_386) was labelled x86_64 so a 32-bit file passed an x86_64 filter."""
    failures = []

    def check(cond, what):
        if not cond:
            failures.append(what)

    check(key("2.35") == key("GLIBC_2.35"), "bare and prefixed versions compare equal")
    check(key("GLIBC_2.2.5") < key("GLIBC_2.3"), "2.2.5 sorts below 2.3")
    check(key("GLIBC_2.35") < key("GLIBC_2.38"), "2.35 sorts below 2.38")
    check(EM[0x03] == "i386", "e_machine 0x03 is EM_386, not x86_64")
    check(EM[0x3E] == "x86_64", "e_machine 0x3E is x86_64")
    check("x86_64" not in ARCH_ALIAS.get("aarch64", set()), "aarch64 does not accept x86_64")
    for bad in ("GLIBC_.35", "", "2.x"):
        try:
            key(bad)
        except ValueError:
            pass
        else:
            failures.append("key(%r) should raise ValueError" % bad)
    if failures:
        for f in failures:
            print("SELF-TEST FAIL: %s" % f)
        return 1
    print("SELF-TEST OK: 6 checks")
    return 0


def main():
    if "--self-test" in sys.argv[1:]:
        return self_test()
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--arch", required=True,
                    help="required: the artifact's own architecture. Without it a foreign-arch\n"
                         "core inside the payload sets the floor (the aarch64 AppImage ships an\n"
                         "x86-64 libemulibrary.so needing 2.38).")
    ap.add_argument("--json")
    ap.add_argument("--max-above", default=None,
                    help="fail if the measured floor exceeds this version: `2.35` or `GLIBC_2.35`")
    a = ap.parse_args()

    total = 0
    seen_arch = {}
    rows, excluded, unreadable = [], [], []
    for dirpath, _dirnames, filenames in os.walk(a.root):
        for name in filenames:
            p = os.path.join(dirpath, name)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            machine = elf_machine(p)
            if machine is None:
                continue
            total += 1
            arch = EM.get(machine, "unknown:%#06x" % machine)
            seen_arch[arch] = seen_arch.get(arch, 0) + 1
            versions, err = glibc_needs(p)
            rel = os.path.relpath(p, a.root)
            if versions is None:
                unreadable.append({"file": rel, "arch": arch, "error": err})
                continue
            top = max(versions, key=key) if versions else None
            row = {"file": rel, "arch": arch, "e_machine": "%#06x" % machine,
                   "needs": sorted(versions, key=key), "top": top}
            wanted = ARCH_ALIAS.get(a.arch, {a.arch})
            if arch not in wanted:
                excluded.append(row)
            else:
                rows.append(row)

    if total == 0:
        print("FAIL: no ELF files under %s — nothing was measured" % a.root)
        return 2
    if not rows:
        print("FAIL: %d ELF files, none matching arch %r" % (total, a.arch))
        return 2

    rows.sort(key=lambda r: key(r["top"]) if r["top"] else (0,), reverse=True)
    floor = rows[0]["top"]
    print("payload: %s" % a.root)
    print("ELF files: %d   measured: %d   excluded (other arch): %d   unreadable: %d"
          % (total, len(rows), len(excluded), len(unreadable)))
    print("arch filter: %s" % a.arch)
    print("e_machine mix: " + ", ".join("%s=%d" % kv for kv in sorted(seen_arch.items())))
    print("max GLIBC need: %s  set by %s" % (floor, rows[0]["file"]))
    # The listing threshold is the gate's, when one was given: a hardcoded 2.35
    # beside a --max-above flag reports the wrong set the first time a leg gates
    # on something else.
    above_label = "GLIBC_" + ".".join(str(n) for n in key(a.max_above or "2.35"))
    above = [r for r in rows if r["top"] and key(r["top"]) > key(above_label)]
    print("files above %s: %d" % (above_label, len(above)))
    for r in rows[:12]:
        print("  %-10s %-16s %s" % (r["top"], r["arch"], r["file"]))
    if excluded:
        print("excluded:" if True else "")
        for r in excluded:
            print("  %-10s %-16s %s" % (r["top"], r["arch"], r["file"]))
    if unreadable:
        print("unreadable:")
        for r in unreadable:
            print("  %-16s %s  %s" % (r["arch"], r["file"], r["error"]))
    if a.json:
        with open(a.json, "w") as fh:
            json.dump({"root": a.root, "total_elf": total, "floor": floor,
                       "floor_file": rows[0]["file"], "rows": rows,
                       "excluded": excluded, "unreadable": unreadable}, fh, indent=1)
        print("json: %s" % a.json)
    if a.max_above and floor and key(floor) > key(a.max_above):
        print("FAIL: %s exceeds %s" % (floor, above_label))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())