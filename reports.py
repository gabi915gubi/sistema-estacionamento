"""Geração de relatórios PDF."""
from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Iterable


def generate_pdf(records: Iterable[dict], output_path: str | Path) -> Path:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:
        raise RuntimeError(
            "A geração de PDF requer ReportLab. Instale com: python -m pip install reportlab"
        ) from exc

    destination = Path(output_path)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph("Relatório de estacionamento", styles["Title"]),
        Spacer(1, 14),
    ]
    rows = [["ID", "Placa", "Vaga", "Entrada", "Saída", "Valor", "Status"]]
    for record in records:
        date_entry = record.get("data") or ""
        time_entry = record.get("entrada") or ""
        date_exit = record.get("data_saida") or ""
        time_exit = record.get("saida") or ""
        exit_label = " ".join(part for part in (date_exit, time_exit) if part) or "—"
        entry_label = " ".join(part for part in (date_entry, time_entry) if part)
        amount = record.get("valor")
        amount_label = f"R$ {float(amount):.2f}" if amount is not None else "—"
        rows.append([
            str(record.get("id", "")),
            escape(str(record.get("placa") or "")),
            escape(str(record.get("vaga") or "—")),
            escape(entry_label),
            escape(exit_label),
            amount_label,
            escape(str(record.get("status") or "")),
        ])

    table = Table(rows, repeatRows=1, colWidths=[28, 58, 42, 92, 92, 58, 54])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#252B30")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("LEADING", (0, 0), (-1, -1), 10),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#C9CED2")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F3F4")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(table)
    destination.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(destination), pagesize=A4, rightMargin=24, leftMargin=24).build(elements)
    return destination
