"""Archival units of the Archivio Storico Magnani (archival.xsl)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from lynx.ingest.source_xml import worksheet_to_source_xml
from lynx.ingest.xslt_runner import apply_stylesheet, load_stylesheet

ROOT = Path(__file__).resolve().parents[1]


def card_workbook() -> Workbook:
    """The layout of ES._Campione_<segnatura>_ASMagnani.xlsx: card of the unit, then sub-units."""

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Foglio1"
    sheet["A1"] = "Unità archivistica - Nuova segnatura: B/8"
    sheet["A2"] = "La scatola di cartone contiene 19 bb. su 20."
    sheet["A3"] = "Vecchia segnatura: 13.1.1-20, genovesi"
    sheet["E3"] = "Cronologia: 1860-1922"
    header = ["N° ORDINE ", "SEGNATURA SOTTOUNITÀ", "CARTIERA", "DATI CAMPIONE",
              "DESCRIZIONE - MOTIVO FILIGRANA ", "NOTE ", "FOTO 1", "FOTO 2", "FOTO 3"]
    for column, value in enumerate(header, start=1):
        sheet.cell(row=4, column=column, value=value)
    sheet.append([7, "Scaffale 13, Scatola 1, Numero 7", "S. Lorenzo", "Brasile bianca\nfabbricata il 1860",
                  '"SELLO FIXO"', "Contiene anche 1 foglio", "#VALUE!", None, None])
    sheet.append([12, None, "Al Masso", "Campioni cerulei", None, None, None, None, None])
    return workbook


def main_xml(workbook: Workbook):
    stylesheet = load_stylesheet(ROOT / "xslt" / "archival.xsl")
    return apply_stylesheet(worksheet_to_source_xml(workbook.active), stylesheet, "main").getroot()


def check_unit_card_and_components():
    root = main_xml(card_workbook())
    unit = root.find("unit")
    assert unit.findtext("Segnatura") == "B/8"
    assert unit.findtext("Vecchia_segnatura") == "13.1.1-20, genovesi"
    assert unit.findtext("Cronologia") == "1860-1922"
    assert unit.findtext("Descrizione").startswith("La scatola di cartone")
    assert unit.findtext("Numero_componenti") == "2"

    first, second = unit.findall("component")
    assert first.get("index") == "5"
    assert first.findtext("Numero_ordine") == "7"
    assert first.findtext("Segnatura_sottounita") == "Scaffale 13, Scatola 1, Numero 7"
    assert first.find("Cartiera").get("code") == "s-lorenzo"
    assert first.findtext("Dati_campione") == "Brasile bianca\nfabbricata il 1860"   # line breaks kept
    assert first.findtext("Filigrana") == '"SELLO FIXO"'
    assert first.findtext("Note") == "Contiene anche 1 foglio"
    assert first.find("Altro") is None                                              # FOTO / #VALUE! left out
    assert second.findtext("Numero_ordine") == "12" and second.find("Segnatura_sottounita") is None


def check_record_ids_are_stable(tmp_path: Path):
    from xml.etree.ElementTree import fromstring

    from lynx.ingest.record_ids import RecordIds, RecordSpec, assign_ids

    specs = [RecordSpec("unit", "unit", "Segnatura"),
             RecordSpec("component", "component", "Numero_ordine", parent="unit")]
    xml = ("<archive><unit><Segnatura>B/8</Segnatura>{}</unit>"
           "<unit><Segnatura>D/119</Segnatura><component><Numero_ordine>7</Numero_ordine></component></unit></archive>")
    rows = "<component><Numero_ordine>7</Numero_ordine></component><component><Numero_ordine>12</Numero_ordine></component>"
    path = tmp_path / "archival_ids.yaml"

    first = fromstring(xml.format(rows))
    registry = RecordIds(path)
    counts, missing = assign_ids(first, registry, specs)
    registry.save()
    assert counts == {"unit": 2, "component": 3} and not missing
    assert [c.findtext("ID") for c in first.iter("component")] == ["1", "2", "3"]   # 7 of D/119 is another one

    # a new row before the others gets the next number; the known ones keep theirs
    second = fromstring(xml.format("<component><Numero_ordine>3</Numero_ordine></component>" + rows))
    registry = RecordIds(path)
    assign_ids(second, registry, specs)
    assert [c.findtext("ID") for c in second.iter("component")] == ["4", "1", "2", "3"]
    assert [u.findtext("ID") for u in second.iter("unit")] == ["1", "2"]


def check_missing_old_signature():
    workbook = card_workbook()
    workbook.active["A3"] = "Vecchia segnatura: non presente"
    assert main_xml(workbook).find("unit/Vecchia_segnatura") is None


class ArchivalTests(unittest.TestCase):
    def test_unit_card_and_components(self):
        check_unit_card_and_components()

    def test_record_ids_are_stable(self):
        with tempfile.TemporaryDirectory() as folder:
            check_record_ids_are_stable(Path(folder))

    def test_missing_old_signature(self):
        check_missing_old_signature()


if __name__ == "__main__":
    unittest.main()
