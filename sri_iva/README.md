# Declaración rápida IVA (SRI)

Script CLI que lee el TXT de **comprobantes Recibidos** exportado del SRI y calcula los casilleros del formulario IVA para pegarlos en el portal.

## Uso

```bash
python3 sri_iva/declarar.py ruta/a/tu_Recibidos.txt \
  --ventas-401 700 \
  --credito-605 598.96

# Ejemplo sintético incluido en el repo:
python3 sri_iva/declarar.py sri_iva/examples/recibidos_ejemplo.txt \
  --ventas-401 700 \
  --credito-605 598.96
```

Opciones útiles:

- `--ventas-421` — IVA de ventas si ya lo tienes (si no, se estima con `--tarifa`, default 15%)
- `--html ruta.html` — reporte HTML con botones Copiar
- `--no-html` — solo salida en terminal

Abre el HTML generado en el navegador y copia casillero por casillero al formulario del SRI.

## Qué calcula desde Recibidos

| Casillero | Origen |
|-----------|--------|
| 500 / 520 | Facturas con IVA > 0 (base / IVA) |
| 502 | Facturas con IVA = 0 (tarifa 0%) |
| 115 | Cantidad de comprobantes recibidos |
| 564 / 565 / 601 / 602 / 615 / 902 | Resumen usando `--ventas-401` y `--credito-605` |

No automatiza el login ni el envío en el portal SRI (eso requiere tu sesión). Te deja los números listos para pegar.
