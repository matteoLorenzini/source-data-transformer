"""``lynx us-workbook``: the Excel file of the Schede US -> one CSV per sheet for the stratigraphic_unit dataset.

The workbook (e.g. US_Digitale_Rilevamento.xlsx) has one sheet per trench (US_data_SAS1, US_data_SAS3, ...)
with the columns of the Scheda US. The dataset reads ``US_data_SAS*.csv``; this command writes them:

- ``Unique_ID`` first: kept for the US already in the CSV files of the output folder, the next free
  numbers for the new ones, unique across all the sheets;
- numbers without ".0" (1041.0 -> 1041); lists stay as written ("1000, -1031");
- the dates: Excel read the day/month dates of the sheets as month/day (07/09/2026, 7 September, became
  9 July), so a date cell is written back day/month swapped ("07/09/2026"); text dates stay as they are.
  ``--keep-dates`` writes the date cells as they are (dd/mm/yyyy);
- "X" in Naturale, Artificiale, Positiva, Negativa becomes the name of the column, as in the CSV files;
- the lists of US of the relations (Sequenza_...) are tidied: "1090. 1077" or "1090; 1077" -> "1090, 1077",
  "- 1058" -> "-1058";
- rows without US_ID and sheets whose name does not start with US_ are skipped.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
from pathlib import Path

FLAG_COLUMNS = ("Naturale", "Artificiale", "Positiva", "Negativa")


def cell_text(value, swap_dates: bool = True) -> str:
    if value is None:
        return ""
    if isinstance(value, dt.datetime) or isinstance(value, dt.date):
        day, month = (value.month, value.day) if swap_dates else (value.day, value.month)
        return f"{day:02d}/{month:02d}/{value.year}"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def relation_list(text: str) -> str:
    """'1090. 1077' / '1090; 1077' -> '1090, 1077'; '- 1058' -> '-1058'."""

    text = re.sub(r"(?<![\d])-\s+(?=\d)", "-", text)
    return re.sub(r"(\d)\s*[.;]\s*(?=-?\d{3})", r"\1, ", text)


def existing_ids(folder: Path) -> dict[str, int]:
    """US_ID -> Unique_ID of the CSV files already in the folder."""

    ids: dict[str, int] = {}
    for path in sorted(folder.glob("US_data_*.csv")):
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                us, uid = (row.get("US_ID") or "").strip(), (row.get("Unique_ID") or "").strip()
                if us and uid.isdigit():
                    ids[us] = int(uid)
    return ids


def convert(workbook: Path, out: Path, swap_dates: bool = True) -> list[tuple[str, int, int]]:
    """Write one CSV per US_ sheet; return (file, rows, new ids) per sheet."""

    import openpyxl

    out.mkdir(parents=True, exist_ok=True)
    ids = existing_ids(out)
    next_id = max(ids.values(), default=0) + 1
    book = openpyxl.load_workbook(workbook, read_only=True, data_only=True)
    written = []
    for sheet in book.worksheets:
        if not sheet.title.startswith("US_"):
            continue
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            continue
        header = [cell_text(h) for h in rows[0]]
        while header and not header[-1]:
            header.pop()
        if "US_ID" not in header:
            continue
        records, new = [], 0
        for raw in rows[1:]:
            values = [cell_text(v, swap_dates) for v in list(raw)[:len(header)]]
            values += [""] * (len(header) - len(values))
            record = dict(zip(header, values))
            us = record["US_ID"]
            if not us:
                continue
            for column in header:
                if column.startswith("Sequenza_") and record[column]:
                    record[column] = relation_list(record[column])
            for column in FLAG_COLUMNS:
                if record.get(column, "").upper() == "X":
                    record[column] = column
            if us not in ids:
                ids[us] = next_id
                next_id += 1
                new += 1
            records.append({"Unique_ID": str(ids[us]), **record})
        path = out / f"{sheet.title}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["Unique_ID", *header])
            writer.writeheader()
            writer.writerows(records)
        written.append((path.name, len(records), new))
    return written


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx us-workbook", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workbook", type=Path, help="Excel file with one US_data_<trench> sheet per trench.")
    parser.add_argument("--out", type=Path, required=True,
                        help="Folder of the CSV files (e.g. lynx_dataset/raw_data/Sabaudia_Project/csv/US).")
    parser.add_argument("--keep-dates", action="store_true",
                        help="Write the date cells as they are, without swapping day and month.")
    return parser


def run(workbook: Path, out: Path, keep_dates: bool = False) -> int:
    if not workbook.is_file():
        print(f"Workbook not found: {workbook}")
        return 2
    for name, rows, new in convert(workbook, out, swap_dates=not keep_dates):
        print(f"{out / name}: {rows} US ({new} new Unique_ID)")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run(args.workbook, args.out, args.keep_dates)
