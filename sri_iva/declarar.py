#!/usr/bin/env python3
"""
Genera los casilleros del Formulario IVA (SRI) a partir del TXT de
comprobantes Recibidos exportado desde el portal.

Uso:
  python3 sri_iva/declarar.py ruta/al/Recibidos.txt
  python3 sri_iva/declarar.py Recibidos.txt --ventas-401 700 --credito-605 598.96
  python3 sri_iva/declarar.py Recibidos.txt --html reporte.html

Solo usa la biblioteca estándar de Python.
"""

from __future__ import annotations

import argparse
import html
import sys
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from pathlib import Path
from typing import Iterable


TWOPLACES = Decimal("0.01")
FOURPLACES = Decimal("0.0000")


def money(value: Decimal) -> Decimal:
    return value.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def ratio(value: Decimal) -> Decimal:
    return value.quantize(FOURPLACES, rounding=ROUND_HALF_UP)


def parse_decimal(raw: str) -> Decimal:
    raw = (raw or "").strip().replace(",", "")
    if not raw:
        return Decimal("0")
    try:
        return Decimal(raw)
    except InvalidOperation:
        return Decimal("0")


@dataclass
class Comprobante:
    ruc_emisor: str
    razon_social: str
    tipo: str
    serie: str
    clave_acceso: str
    fecha_autorizacion: str
    fecha_emision: str
    identificacion_receptor: str
    base: Decimal
    iva: Decimal
    importe_total: Decimal
    doc_modificado: str

    @property
    def es_nota_credito(self) -> bool:
        t = self.tipo.lower()
        return "crédito" in t or "credito" in t or t.startswith("n/c") or "nota de crédito" in t

    @property
    def es_factura(self) -> bool:
        return "factura" in self.tipo.lower()

    @property
    def tiene_iva(self) -> bool:
        return self.iva > 0


@dataclass
class TotalesCompras:
    base_gravada: Decimal = Decimal("0")
    iva_gravada: Decimal = Decimal("0")
    base_tarifa_0: Decimal = Decimal("0")
    base_nc_gravada: Decimal = Decimal("0")
    iva_nc: Decimal = Decimal("0")
    base_nc_0: Decimal = Decimal("0")
    comprobantes: int = 0
    notas_credito: int = 0
    por_tipo: Counter = field(default_factory=Counter)
    detalle_gravados: list = field(default_factory=list)
    detalle_tarifa_0: list = field(default_factory=list)
    detalle_nc: list = field(default_factory=list)


@dataclass
class Casilleros:
    values: dict[str, Decimal]
    notes: list[str]
    periodo: str
    receptor: str


def read_recibidos(path: Path) -> list[Comprobante]:
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise SystemExit(f"No se pudo leer {path} con encodings conocidos")

    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise SystemExit(f"Archivo vacío: {path}")

    header = lines[0].split("\t")
    expected = {
        "RUC_EMISOR",
        "RAZON_SOCIAL_EMISOR",
        "TIPO_COMPROBANTE",
        "SERIE_COMPROBANTE",
        "CLAVE_ACCESO",
        "FECHA_AUTORIZACION",
        "FECHA_EMISION",
        "IDENTIFICACION_RECEPTOR",
        "VALOR_SIN_IMPUESTOS",
        "IVA",
        "IMPORTE_TOTAL",
    }
    missing = expected - set(header)
    if missing:
        raise SystemExit(f"Faltan columnas en el TXT: {sorted(missing)}")

    docs: list[Comprobante] = []
    for line in lines[1:]:
        parts = line.split("\t")
        while len(parts) < len(header):
            parts.append("")
        row = dict(zip(header, parts))
        docs.append(
            Comprobante(
                ruc_emisor=row.get("RUC_EMISOR", "").strip(),
                razon_social=row.get("RAZON_SOCIAL_EMISOR", "").strip(),
                tipo=row.get("TIPO_COMPROBANTE", "").strip(),
                serie=row.get("SERIE_COMPROBANTE", "").strip(),
                clave_acceso=row.get("CLAVE_ACCESO", "").strip(),
                fecha_autorizacion=row.get("FECHA_AUTORIZACION", "").strip(),
                fecha_emision=row.get("FECHA_EMISION", "").strip(),
                identificacion_receptor=row.get("IDENTIFICACION_RECEPTOR", "").strip(),
                base=parse_decimal(row.get("VALOR_SIN_IMPUESTOS", "0")),
                iva=parse_decimal(row.get("IVA", "0")),
                importe_total=parse_decimal(row.get("IMPORTE_TOTAL", "0")),
                doc_modificado=row.get("NUMERO_DOCUMENTO_MODIFICADO", "").strip(),
            )
        )
    return docs


def aggregate(docs: Iterable[Comprobante]) -> TotalesCompras:
    t = TotalesCompras()
    for d in docs:
        t.por_tipo[d.tipo or "(sin tipo)"] += 1
        if d.es_nota_credito:
            t.notas_credito += 1
            t.detalle_nc.append(d)
            if d.tiene_iva:
                t.base_nc_gravada += d.base
                t.iva_nc += d.iva
            else:
                t.base_nc_0 += d.base
            continue

        # Facturas y demás comprobantes de compra
        t.comprobantes += 1
        if d.tiene_iva:
            t.base_gravada += d.base
            t.iva_gravada += d.iva
            t.detalle_gravados.append(d)
        else:
            t.base_tarifa_0 += d.base
            t.detalle_tarifa_0.append(d)
    return t


def detect_periodo(docs: list[Comprobante]) -> str:
    months = Counter()
    for d in docs:
        fe = d.fecha_emision
        if len(fe) >= 10 and fe[2] == "/":
            months[fe[3:10]] += 1
        elif len(fe) >= 7 and fe[4] == "-":
            months[f"{fe[5:7]}/{fe[0:4]}"] += 1
    if not months:
        return "(periodo no detectado)"
    return months.most_common(1)[0][0]


def build_casilleros(
    compras: TotalesCompras,
    docs: list[Comprobante],
    ventas_401: Decimal,
    ventas_421: Decimal | None,
    credito_605: Decimal,
    tarifa_ventas: Decimal,
) -> Casilleros:
    notes: list[str] = []
    periodo = detect_periodo(docs)
    receptor = Counter(d.identificacion_receptor for d in docs).most_common(1)[0][0] if docs else ""

    # COMPRAS — valores brutos
    c500 = money(compras.base_gravada)
    c520 = money(compras.iva_gravada)
    c502 = money(compras.base_tarifa_0)
    c522 = money(Decimal("0"))

    # Valor neto = bruto - N/C del período
    c510 = money(c500 - money(compras.base_nc_gravada))
    c512 = money(c502 - money(compras.base_nc_0))
    # IVA neto de compras gravadas (después de N/C)
    iva_neto = money(c520 - money(compras.iva_nc))

    c509 = money(c500 + c502)  # ampliar si se agregan más filas
    c519 = money(c510 + c512)
    c529 = iva_neto

    if compras.notas_credito:
        notes.append(
            f"Se detectaron {compras.notas_credito} nota(s) de crédito: "
            f"descontadas en netos (510/512) e IVA."
        )

    # Factor de proporcionalidad (casillero 563)
    # Simplificación habitual: ventas gravadas / (gravadas + tarifa 0 + exportaciones locales relevantes)
    # Aquí solo recibimos ventas 401 (gravadas). Si no hay ventas a 0% informadas, factor = 1.
    ventas_gravadas = money(ventas_401)
    if ventas_gravadas > 0:
        factor = ratio(Decimal("1"))
        notes.append(
            "Factor 563 = 1.0000 (solo se informó ventas gravadas en 401; "
            "si tienes ventas tarifa 0% u otras, ajústalo manualmente)."
        )
    else:
        factor = ratio(Decimal("0"))
        notes.append(
            "No hay ventas en 401: factor 563 = 0.0000. "
            "Si eres agente de retención o régimen especial, revisa el formulario."
        )

    credito_bruto = iva_neto
    c564 = money(credito_bruto * factor)
    c565 = money(credito_bruto - c564)

    # VENTAS
    if ventas_421 is None and ventas_gravadas > 0:
        ventas_421 = money(ventas_gravadas * tarifa_ventas / Decimal("100"))
        notes.append(
            f"IVA ventas (421) estimado = {ventas_401} × {tarifa_ventas}% = {ventas_421}. "
            "Usa --ventas-421 si ya lo tienes del TXT de Emitidos."
        )
    elif ventas_421 is None:
        ventas_421 = money(Decimal("0"))

    c401 = money(ventas_401)
    c411 = c401  # sin N/C de ventas informadas
    c421 = money(ventas_421)
    c409 = c401
    c419 = c411
    c429 = c421
    c482 = c429
    c499 = c482  # sin ajustes adicionales

    # RESUMEN IMPOSITIVO
    diferencia = money(c499 - c564)
    if diferencia > 0:
        c601 = diferencia
        c602 = money(Decimal("0"))
    else:
        c601 = money(Decimal("0"))
        c602 = money(-diferencia)

    c605 = money(credito_605)
    # Saldo a pagar vs crédito a arrastrar (simplificado sin casilleros 603-614/621-623)
    saldo_neto = money(c601 - c602 - c605)
    if saldo_neto > 0:
        c620 = saldo_neto
        c615 = money(Decimal("0"))
    else:
        c620 = money(Decimal("0"))
        c615 = money(-saldo_neto)
    c699 = c620
    c859 = c699
    c902 = c859

    values = {
        # Ventas
        "401": c401,
        "411": c411,
        "421": c421,
        "409": c409,
        "419": c419,
        "429": c429,
        "482": c482,
        "499": c499,
        "111": Decimal("0"),  # comprobantes emitidos: desconocido sin TXT Emitidos
        "113": Decimal("0"),
        # Compras (500/502 = bruto; 510/512 = neto tras N/C; 520/529 = IVA neto)
        "500": c500,
        "510": c510,
        "520": iva_neto,
        "502": c502,
        "512": c512,
        "522": c522,
        "509": c509,
        "519": c519,
        "529": c529,
        "563": factor,
        "564": c564,
        "565": c565,
        "115": Decimal(compras.comprobantes),
        "117": Decimal("0"),
        # Resumen
        "601": c601,
        "602": c602,
        "605": c605,
        "615": c615,
        "620": c620,
        "699": c699,
        "859": c859,
        "902": c902,
    }

    notes.append(
        "Los supermercados/facturas mixtas traen base total + IVA parcial en el TXT; "
        "sin el XML no se puede separar tarifa 0% vs gravada línea a línea. "
        "Este script pone IVA>0 en 500/520 y IVA=0 en 502."
    )
    if values["111"] == 0:
        notes.append(
            "Casillero 111 (comprobantes emitidos) queda en 0: pasa también el TXT de "
            "Emitidos o completa 111 manualmente en el SRI."
        )

    return Casilleros(values=values, notes=notes, periodo=periodo, receptor=receptor)


def fmt(code: str, values: dict[str, Decimal]) -> str:
    v = values[code]
    if code in {"115", "117", "111", "113"}:
        return str(int(v))
    if code == "563":
        return f"{v:.4f}"
    return f"{v:.2f}"


def print_report(cas: Casilleros, compras: TotalesCompras, path: Path) -> None:
    v = cas.values
    print("=" * 72)
    print("GUÍA RÁPIDA — Formulario IVA (SRI) desde Recibidos")
    print("=" * 72)
    print(f"Archivo     : {path}")
    print(f"Periodo     : {cas.periodo}")
    print(f"Receptor    : {cas.receptor}")
    print(f"Comprobantes: {compras.comprobantes} factura(s), {compras.notas_credito} N/C")
    print(f"Tipos       : {dict(compras.por_tipo)}")
    print()
    print("--- VENTAS (completa con Emitidos si aplica) ---")
    for code, label in [
        ("401", "Ventas locales gravadas tarifa ≠ 0 (base)"),
        ("411", "Valor neto ventas gravadas"),
        ("421", "IVA generado ventas"),
        ("409", "TOTAL ventas (bruto)"),
        ("419", "TOTAL ventas (neto)"),
        ("429", "TOTAL impuesto generado"),
        ("482", "Total impuesto generado del mes"),
        ("499", "TOTAL impuesto a liquidar este mes"),
        ("111", "Total comprobantes de venta emitidos"),
    ]:
        print(f"  [{code}] {fmt(code, v):>12}  {label}")

    print()
    print("--- COMPRAS (desde tu TXT Recibidos) ---")
    for code, label in [
        ("500", "Adquisiciones con crédito tributario tarifa ≠ 0 (bruto/base)"),
        ("510", "Adquisiciones gravadas (neto)"),
        ("520", "IVA compras gravadas"),
        ("502", "Adquisiciones tarifa 0%"),
        ("512", "Adquisiciones tarifa 0% (neto)"),
        ("509", "TOTAL adquisiciones (bruto)"),
        ("519", "TOTAL adquisiciones (neto)"),
        ("529", "TOTAL IVA adquisiciones"),
        ("563", "Factor de proporcionalidad"),
        ("564", "Crédito tributario aplicable en este período"),
        ("565", "IVA no considerado como crédito tributario"),
        ("115", "Total comprobantes de venta recibidos"),
        ("117", "Total notas de venta recibidas"),
    ]:
        print(f"  [{code}] {fmt(code, v):>12}  {label}")

    print()
    print("--- RESUMEN IMPOSITIVO / TOTALES ---")
    for code, label in [
        ("601", "Impuesto causado"),
        ("602", "Crédito tributario aplicable (si 499-564 < 0)"),
        ("605", "Saldo crédito tributario mes anterior"),
        ("615", "Saldo crédito tributario para el próximo mes (sugerido)"),
        ("620", "SUBTOTAL A PAGAR"),
        ("699", "TOTAL impuesto por percepción/retenciones en ventas"),
        ("859", "TOTAL consolidado IVA"),
        ("902", "TOTAL IMPUESTO A PAGAR"),
    ]:
        print(f"  [{code}] {fmt(code, v):>12}  {label}")

    print()
    print("--- NOTAS ---")
    for n in cas.notes:
        print(f"  • {n}")
    print()
    print("Copia estos valores al formulario en línea del SRI (casillero por casillero).")
    print("=" * 72)


def write_html(cas: Casilleros, compras: TotalesCompras, path: Path, out: Path) -> None:
    v = cas.values

    def row(code: str, label: str, section: str) -> str:
        return (
            f"<tr data-section='{html.escape(section)}'>"
            f"<td><code>{html.escape(code)}</code></td>"
            f"<td>{html.escape(label)}</td>"
            f"<td class='val' id='c{html.escape(code)}'>{html.escape(fmt(code, v))}</td>"
            f"<td><button type='button' onclick=\"copyVal('c{html.escape(code)}')\">Copiar</button></td>"
            f"</tr>"
        )

    sections = [
        (
            "VENTAS",
            [
                ("401", "Ventas locales gravadas tarifa ≠ 0 (base)"),
                ("411", "Valor neto ventas gravadas"),
                ("421", "IVA generado ventas"),
                ("409", "TOTAL ventas (bruto)"),
                ("419", "TOTAL ventas (neto)"),
                ("429", "TOTAL impuesto generado"),
                ("482", "Total impuesto generado del mes"),
                ("499", "TOTAL impuesto a liquidar este mes"),
                ("111", "Total comprobantes de venta emitidos"),
            ],
        ),
        (
            "COMPRAS",
            [
                ("500", "Adquisiciones con crédito tributario tarifa ≠ 0"),
                ("510", "Adquisiciones gravadas (neto)"),
                ("520", "IVA compras gravadas"),
                ("502", "Adquisiciones tarifa 0%"),
                ("512", "Adquisiciones tarifa 0% (neto)"),
                ("509", "TOTAL adquisiciones (bruto)"),
                ("519", "TOTAL adquisiciones (neto)"),
                ("529", "TOTAL IVA adquisiciones"),
                ("563", "Factor de proporcionalidad"),
                ("564", "Crédito tributario aplicable"),
                ("565", "IVA no considerado crédito"),
                ("115", "Comprobantes de venta recibidos"),
                ("117", "Notas de venta recibidas"),
            ],
        ),
        (
            "RESUMEN / TOTALES",
            [
                ("601", "Impuesto causado"),
                ("602", "Crédito tributario del período"),
                ("605", "Saldo crédito mes anterior"),
                ("615", "Saldo crédito próximo mes (sugerido)"),
                ("620", "Subtotal a pagar"),
                ("699", "Total percepción/retenciones"),
                ("859", "Total consolidado IVA"),
                ("902", "TOTAL IMPUESTO A PAGAR"),
            ],
        ),
    ]

    body_rows = []
    for title, items in sections:
        body_rows.append(
            f"<tr class='sec'><td colspan='4'>{html.escape(title)}</td></tr>"
        )
        for code, label in items:
            body_rows.append(row(code, label, title))

    notes = "".join(f"<li>{html.escape(n)}</li>" for n in cas.notes)
    detalle = []
    for d in compras.detalle_gravados + compras.detalle_tarifa_0:
        detalle.append(
            "<tr>"
            f"<td>{html.escape(d.fecha_emision)}</td>"
            f"<td>{html.escape(d.razon_social[:40])}</td>"
            f"<td>{html.escape(d.serie)}</td>"
            f"<td class='val'>{d.base:.2f}</td>"
            f"<td class='val'>{d.iva:.2f}</td>"
            f"<td class='val'>{d.importe_total:.2f}</td>"
            f"<td>{'500/520' if d.tiene_iva else '502'}</td>"
            "</tr>"
        )

    content = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<title>Guía IVA SRI — {html.escape(cas.periodo)}</title>
<style>
  :root {{ font-family: system-ui, sans-serif; color: #122; }}
  body {{ max-width: 980px; margin: 24px auto; padding: 0 16px; background: #f6f8fb; }}
  h1 {{ margin-bottom: 4px; }}
  .meta {{ color: #456; margin-bottom: 16px; }}
  .card {{ background: white; border-radius: 12px; padding: 16px; box-shadow: 0 1px 4px #0001; margin-bottom: 16px; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid #e6ebf2; text-align: left; }}
  tr.sec td {{ background: #1f4b99; color: white; font-weight: 700; }}
  td.val {{ font-variant-numeric: tabular-nums; font-weight: 700; color: #0b5; font-size: 1.05rem; }}
  button {{ cursor: pointer; border: 1px solid #c9d4e5; background: #eef3fb; border-radius: 8px; padding: 4px 10px; }}
  button:hover {{ background: #dce7f8; }}
  .ok {{ color: #0a7; font-weight: 600; }}
  code {{ background: #eef2f7; padding: 2px 6px; border-radius: 4px; }}
</style>
</head>
<body>
  <h1>Guía para llenar el Formulario IVA (SRI)</h1>
  <p class="meta">
    Archivo: <code>{html.escape(str(path))}</code><br/>
    Período detectado: <strong>{html.escape(cas.periodo)}</strong> ·
    Receptor: <strong>{html.escape(cas.receptor)}</strong> ·
    Comprobantes: <strong>{compras.comprobantes}</strong>
  </p>
  <div class="card">
    <p>Haz clic en <strong>Copiar</strong> e pégalo en el casillero correspondiente del portal SRI.</p>
    <p id="status" class="ok"></p>
    <table>
      <thead><tr><th>Casillero</th><th>Descripción</th><th>Valor</th><th></th></tr></thead>
      <tbody>
        {''.join(body_rows)}
      </tbody>
    </table>
  </div>
  <div class="card">
    <h2>Notas</h2>
    <ul>{notes}</ul>
  </div>
  <div class="card">
    <h2>Detalle de comprobantes recibidos</h2>
    <table>
      <thead><tr><th>Fecha</th><th>Emisor</th><th>Serie</th><th>Base</th><th>IVA</th><th>Total</th><th>Va a</th></tr></thead>
      <tbody>{''.join(detalle)}</tbody>
    </table>
  </div>
<script>
function copyVal(id) {{
  const t = document.getElementById(id).innerText.trim();
  navigator.clipboard.writeText(t).then(() => {{
    document.getElementById('status').innerText = 'Copiado: ' + t;
  }});
}}
</script>
</body>
</html>
"""
    out.write_text(content, encoding="utf-8")
    print(f"HTML generado: {out.resolve()}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Calcula casilleros del Formulario IVA (SRI) desde TXT Recibidos"
    )
    p.add_argument("txt", type=Path, help="Archivo TXT de comprobantes Recibidos (tab-separated)")
    p.add_argument(
        "--ventas-401",
        type=str,
        default="0",
        help="Base de ventas gravadas (casillero 401). Ej: 700",
    )
    p.add_argument(
        "--ventas-421",
        type=str,
        default=None,
        help="IVA generado en ventas (casillero 421). Si se omite, se estima con --tarifa",
    )
    p.add_argument(
        "--credito-605",
        type=str,
        default="0",
        help="Saldo de crédito tributario del mes anterior (casillero 605)",
    )
    p.add_argument(
        "--tarifa",
        type=str,
        default="15",
        help="Tarifa IVA %% para estimar 421 si no se pasa --ventas-421 (default 15)",
    )
    p.add_argument(
        "--html",
        type=Path,
        default=None,
        help="Ruta del reporte HTML (si se omite, se escribe junto al TXT)",
    )
    p.add_argument("--no-html", action="store_true", help="No generar HTML")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path: Path = args.txt
    if not path.is_file():
        print(f"No existe el archivo: {path}", file=sys.stderr)
        return 1

    docs = read_recibidos(path)
    if not docs:
        print("No hay comprobantes en el archivo.", file=sys.stderr)
        return 1

    compras = aggregate(docs)
    cas = build_casilleros(
        compras,
        docs,
        ventas_401=parse_decimal(args.ventas_401),
        ventas_421=None if args.ventas_421 is None else parse_decimal(args.ventas_421),
        credito_605=parse_decimal(args.credito_605),
        tarifa_ventas=parse_decimal(args.tarifa),
    )
    print_report(cas, compras, path)

    if not args.no_html:
        out = args.html or path.with_suffix(".iva_guia.html")
        write_html(cas, compras, path, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
