#!/usr/bin/env python3
"""Генерация SQL-справочников из таблиц Navtelecom (нужен openpyxl, только для разработчика).

    python3 scripts/gen_seeds.py vendor/event_codes.xlsx vendor/user_params.xlsx
пишет migrations/0001_event_codes.sql и migrations/0002_user_param_aliases.sql
"""
from __future__ import annotations

import sys
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent


def q(v) -> str:
    if v is None or str(v).strip() == "":
        return "NULL"
    return "'" + str(v).strip().replace("'", "''") + "'"


def event_codes(path: str) -> str:
    ws = openpyxl.load_workbook(path, data_only=True).active
    rows = list(ws.iter_rows(values_only=True))[1:]
    lines = ["-- Коды событий Navtelecom (источник: Коды_событий_Navtelecom.xlsx). Автогенерация.",
             "INSERT INTO event_codes (code, code_hex, alias, description, note) VALUES"]
    vals = []
    for hx, dec, alias, descr, note in rows:
        if dec is None:
            continue
        vals.append(f"({int(dec)}, {q(hx)}, {q(alias)}, {q(descr)}, {q(note)})")
    lines.append(",\n".join(vals))
    lines.append("ON CONFLICT (code) DO UPDATE SET code_hex = EXCLUDED.code_hex, alias = EXCLUDED.alias,"
                 " description = EXCLUDED.description, note = EXCLUDED.note;")
    return "\n".join(lines) + "\n"


def user_params(path: str) -> str:
    ws = openpyxl.load_workbook(path, data_only=True)["Параметры"]
    rows = list(ws.iter_rows(values_only=True))[1:]
    lines = ["-- Псевдонимы пользовательских параметров (источник: Пользовательские_параметры_Navtelecom.xlsx).",
             "INSERT INTO user_param_aliases (alias, grp, description, value_type, source, note) VALUES"]
    vals, seen = [], set()
    for grp, alias, descr, typ, src, note, note2 in rows:
        if not alias or alias in seen:
            continue
        seen.add(alias)
        full_note = "; ".join(str(x) for x in (note, note2) if x)
        vals.append(f"({q(alias)}, {q(grp)}, {q(descr)}, {q(typ)}, {q(src)}, {q(full_note)})")
    lines.append(",\n".join(vals))
    lines.append("ON CONFLICT (alias) DO UPDATE SET grp = EXCLUDED.grp, description = EXCLUDED.description,"
                 " value_type = EXCLUDED.value_type, source = EXCLUDED.source, note = EXCLUDED.note;")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ev = sys.argv[1] if len(sys.argv) > 1 else "vendor/event_codes.xlsx"
    up = sys.argv[2] if len(sys.argv) > 2 else "vendor/user_params.xlsx"
    (ROOT / "migrations" / "0001_event_codes.sql").write_text(event_codes(ev), encoding="utf-8")
    (ROOT / "migrations" / "0002_user_param_aliases.sql").write_text(user_params(up), encoding="utf-8")
    print("ok")
