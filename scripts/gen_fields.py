#!/usr/bin/env python3
"""Генератор src/navtelecom/protocol/fields_table.py из таблицы Navtelecom
«FLEX Parameters Description RU_EN.xlsx» (лист «Основной пакет (~A, ~T, ~C)»).

Запуск (нужен openpyxl, только для разработчика):
    python3 scripts/gen_fields.py vendor/flex_params.xlsx > src/navtelecom/protocol/fields_table.py

Размеры полей дополнительно сверены с PDF «Протокол NTCB/FLEX v6.1», Приложение A.1.
"""
from __future__ import annotations

import re
import sys
from collections import OrderedDict

import openpyxl

SHEET = "Основной пакет (~A, ~T, ~C)"

# Базовые имена для полей-битовых масок (целое значение поля сохраняется под этим именем).
BITFIELD_BASE = {
    4: "status", 5: "modules_st", 6: "modules_st2", 8: "nav_state",
    29: "inputs1", 30: "inputs2", 31: "outputs1", 32: "outputs2",
    72: "prec_info", 98: "tacho_drivers", 100: "tacho_state",
    118: "autoinf_status", 122: "camera_status", 123: "status2",
    124: "modules_st3", 125: "connection_st", 126: "inputs3",
    139: "accel_st", 145: "thld_spd_st", 146: "thld_accel_st",
    171: "flowsens_status", 201: "can_info_st", 203: "can_alarm_st",
}

# Поля, где в таблице стоит «подставляются вместо базового параметра».
OVERRIDE_NAMES = {
    73: [("hp_lat", 0, "i64"), ("hp_lon", 8, "i64")],
    74: "hp_altitude", 75: "hp_course", 76: "hp_speed",
}

# Поля, которые декодируются специальным кодом (см. records.py).
SPECIAL = {53: "can_fuel", 66: "can_dfl"}

FMT_MAP = {
    "U8": "u8", "I8": "i8", "S8": "i8", "U16": "u16", "I16": "i16",
    "U32": "u32", "I32": "i32", "U64": "u64", "I64": "i64",
    "FLOAT": "f32", "DOUBLE": "f64",
}
SIZE_FMT = {1: "u8", 2: "u16", 4: "u32", 8: "u64"}


def fmt_of(raw: str, size: int) -> str:
    raw = (raw or "").strip().upper()
    first = raw.split(",")[0].strip()
    if first in FMT_MAP:
        return FMT_MAP[first]
    return SIZE_FMT.get(size, "bytes")


def clean_name(s) -> str | None:
    if s is None:
        return None
    s = str(s).strip().split("\n")[0].strip()
    if not s or s.lower() in ("нет", "-") or s.startswith("Формула") or s.startswith("("):
        return None
    if s.startswith("подставляются"):
        return None
    s = s.split(" ")[0].replace(":", "_")
    return s if re.fullmatch(r"[a-z][a-z0-9_]*", s) else None


def parse_bits(bits: str):
    bits = str(bits).strip()
    if bits.endswith(".0"):
        bits = bits[:-2]
    if "-" in bits:
        lo, hi = bits.split("-")
        return int(lo), int(hi)
    return int(bits), int(bits)


def parse_bytes(b: str):
    b = str(b).strip()
    if b.endswith(".0"):
        b = b[:-2]
    if "-" in b:
        lo, hi = b.split("-")
        return int(lo) - 1, int(hi) - int(lo) + 1
    return int(b) - 1, 1


def main(path: str) -> None:
    wb = openpyxl.load_workbook(path, data_only=True)
    rows = list(wb[SHEET].iter_rows(values_only=True))
    groups: "OrderedDict[int, list]" = OrderedDict()
    for r in rows[8:]:
        try:
            n = int(str(r[1]).strip())
        except (TypeError, ValueError):
            continue
        groups.setdefault(n, []).append(r)

    out = []
    for n in range(1, 256):
        rs = groups[n]
        size = int(float(rs[0][3]))
        title = str(rs[0][2]).replace("\n", " ").strip()
        fmt = fmt_of(rs[0][4], size)
        name = None
        subs = []   # (name, offset, fmt)
        bits = []   # (name, lo, hi)

        if n in SPECIAL:
            name = SPECIAL[n]
        elif n in OVERRIDE_NAMES:
            v = OVERRIDE_NAMES[n]
            if isinstance(v, str):
                name = v
            else:
                name = "hp_coords"
                subs = list(v)
        elif 207 <= n <= 255:
            if n <= 222:
                name, fmt = f"user_1u_{n - 206}", "u8"
            elif n <= 237:
                name, fmt = f"user_2u_{n - 222}", "u16"
            elif n <= 252:
                name, fmt = f"user_4u_{n - 237}", "u32"
            else:
                name, fmt = f"user_8u_{n - 252}", "u64"
        elif len(rs) == 1 and rs[0][5] in (None, "") and rs[0][6] in (None, ""):
            name = clean_name(rs[0][8]) or f"f{n}"
        else:
            name = BITFIELD_BASE.get(n, f"f{n}")
            for r in rs:
                byte_col, bit_col = r[5], r[6]
                sname = clean_name(r[8])
                if byte_col not in (None, "") and bit_col in (None, ""):
                    off, ln = parse_bytes(byte_col)
                    sfmt = fmt_of(r[4], ln)
                    if sname is None:
                        # «№ колеса» у датчиков давления в шинах
                        if n in (94, 95, 96, 97):
                            idx = len([s for s in subs if s[0].startswith("tpms_wheel")])
                            first = {94: 1, 95: 3, 96: 7, 97: 15}[n]
                            sname = f"tpms_wheel_{first + idx}"
                        else:
                            sname = f"f{n}_b{off + 1}"
                    subs.append((sname, off, sfmt))
                elif bit_col not in (None, ""):
                    lo, hi = parse_bits(bit_col)
                    if byte_col not in (None, "") and n in (146, 182, 204):
                        off, _ = parse_bytes(byte_col)
                        lo, hi = lo + off * 8, hi + off * 8
                    if sname is None or sname == name:
                        # Нумерация битов в именах — с 1, как в документации Navtelecom
                        # (status_1 = бит 0). Диапазон: status_4_5 = биты 3..4.
                        sname = f"{name}_{lo + 1}" if lo == hi else f"{name}_{lo + 1}_{hi + 1}"
                    if n == 72 and (lo, hi) == (2, 7):
                        sname = "prec_sats"
                    bits.append((sname, lo, hi))
            if n == 204:
                bits = [b for b in bits if b[2] < 8]
                subs = [("can_fault", 1, "u32")]
                name = "can_fault_st"
                fmt = "u8"
            if n == 182:
                subs = [("fridge_mode", 1, "u8")]
                bits = [b for b in bits if b[2] < 8]
                name, fmt = "fridge_state", "u8"
        out.append((n, name, size, fmt, title, subs, bits))

    print('"""АВТОСГЕНЕРИРОВАНО scripts/gen_fields.py из FLEX Parameters Description RU_EN.xlsx.')
    print("Не редактировать вручную.")
    print()
    print("FIELDS[n] = (name, size, fmt, title, subfields, bitfields)")
    print("  subfields: ((name, offset, fmt), ...) — для составных полей")
    print("  bitfields: ((name, lo_bit, hi_bit), ...) — для битовых полей (биты от младшего)")
    print('"""')
    print("# flake8: noqa")
    print("FIELDS = {")
    for n, name, size, fmt, title, subs, bits in out:
        print(f"    {n}: ({name!r}, {size}, {fmt!r}, {title!r}, {tuple(subs)!r}, {tuple(bits)!r}),")
    print("}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "vendor/flex_params.xlsx")
