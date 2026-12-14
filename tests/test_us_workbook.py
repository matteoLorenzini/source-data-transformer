"""lynx us-workbook: Excel of the Schede US -> one CSV per trench, Unique_ID kept or generated."""

from __future__ import annotations

import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path

import openpyxl

from lynx.ingest.us_workbook import convert

HEADER = ["US_ID", "Naturale", "Positiva", "Data_rilevamento", "Sequenza_stratigrafica_posteriore_a"]


def rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class WorkbookTest(unittest.TestCase):
    def test_convert(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            with (tmp / "US_data_SAS1.csv").open("w", encoding="utf-8", newline="") as handle:
                csv.writer(handle).writerows([["Unique_ID", *HEADER], ["7", "1041", "", "Positiva", "", ""]])
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.title = "US_data_SAS1"
            sheet.append(HEADER)
            sheet.append([1041.0, None, "X", dt.datetime(2026, 7, 9), None])
            sheet = book.create_sheet("US_data_SAS3")
            sheet.append(HEADER)
            sheet.append([3000.0, "X", "X", "15/09/2026", 3011.0])
            sheet.append([None, None, None, None, None])
            sheet.append(["-3007", None, None, dt.datetime(2026, 1, 10), "3009. 3010; - 3011"])
            book.create_sheet("Valori_predefiniti").append(["Naturale"])
            book.save(tmp / "US.xlsx")

            written = convert(tmp / "US.xlsx", tmp)
            self.assertEqual(written, [("US_data_SAS1.csv", 1, 0), ("US_data_SAS3.csv", 2, 2)])
            first = rows(tmp / "US_data_SAS1.csv")[0]
            self.assertEqual((first["Unique_ID"], first["Positiva"], first["Data_rilevamento"]),
                             ("7", "Positiva", "07/09/2026"))
            sas3 = rows(tmp / "US_data_SAS3.csv")
            self.assertEqual([r["Unique_ID"] for r in sas3], ["8", "9"])
            self.assertEqual((sas3[0]["US_ID"], sas3[0]["Naturale"], sas3[0]["Sequenza_stratigrafica_posteriore_a"]),
                             ("3000", "Naturale", "3011"))
            self.assertEqual(sas3[1]["Data_rilevamento"], "01/10/2026")
            self.assertEqual(sas3[1]["Sequenza_stratigrafica_posteriore_a"], "3009, 3010, -3011")
            self.assertFalse((tmp / "Valori_predefiniti.csv").exists())

            convert(tmp / "US.xlsx", tmp)                     # again: the same ids
            self.assertEqual([r["Unique_ID"] for r in rows(tmp / "US_data_SAS3.csv")], ["8", "9"])


if __name__ == "__main__":
    unittest.main()
