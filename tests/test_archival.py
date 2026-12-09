"""Archival units of the Archivio Storico Magnani (archival.xsl)."""

from __future__ import annotations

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


def test_unit_card_and_subunits():
    root = main_xml(card_workbook())
    unit = root.find("unit")
    assert unit.findtext("Codice") == "B-8"
    assert unit.findtext("Segnatura") == "B/8"
    assert unit.findtext("Vecchia_segnatura") == "13.1.1-20, genovesi"
    assert unit.findtext("Cronologia") == "1860-1922"
    assert unit.findtext("Descrizione").startswith("La scatola di cartone")

    first, second = unit.findall("subunit")
    assert first.get("index") == "5"
    assert first.findtext("Codice") == "B-8_7"
    assert first.findtext("Segnatura_sottounita") == "Scaffale 13, Scatola 1, Numero 7"
    assert first.find("Cartiera").get("code") == "s-lorenzo"
    assert first.findtext("Dati_campione") == "Brasile bianca\nfabbricata il 1860"   # line breaks kept
    assert first.findtext("Filigrana") == '"SELLO FIXO"'
    assert first.findtext("Note") == "Contiene anche 1 foglio"
    assert first.find("Altro") is None                                              # FOTO / #VALUE! left out
    assert second.findtext("Codice") == "B-8_12" and second.find("Segnatura_sottounita") is None


def test_missing_old_signature():
    workbook = card_workbook()
    workbook.active["A3"] = "Vecchia segnatura: non presente"
    assert main_xml(workbook).find("unit/Vecchia_segnatura") is None
