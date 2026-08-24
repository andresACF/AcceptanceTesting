# AcceptanceTesting

Taller Ingeniería de Software 2 — CLI To-Do List + Behave.

## Cursor Cloud specific instructions

### Services

| Service | How to run | Notes |
|---------|------------|-------|
| Todo CLI | `cd AcceptanceTesting && PYTHONPATH=. python3 main.py` | Interactive menu; in-memory only |
| SRI IVA helper | `python3 sri_iva/declarar.py <Recibidos.txt> [--ventas-401 N] [--credito-605 N]` | Stdlib only; writes an HTML fill guide |

No database, Docker, or background servers are required for the Todo app.

### Lint / test / run

- Syntax check: `python3 -m py_compile AcceptanceTesting/main.py AcceptanceTesting/todo_list.py`
- Unit tests: `cd AcceptanceTesting && PYTHONPATH=. python3 -m pytest tests/ -v` — **currently fail** (tests call `add_task` with 4 args; implementation requires `creator`)
- Acceptance (Behave): `cd AcceptanceTesting && PYTHONPATH=. python3 -m behave features/` — ensure `~/.local/bin` is on `PATH` (or always use `python3 -m behave`). Only the first scenario has matching steps for the empty-list flow; other scenarios error on undefined/pending table steps depending on Behave matching
- SRI helper smoke: `python3 sri_iva/declarar.py sri_iva/examples/recibidos_ejemplo.txt --ventas-401 700 --credito-605 598.96`

### Gotchas

- Prefer `python3 -m pytest` and `python3 -m behave` over bare `pytest`/`behave` so user-site scripts are not required.
- Recibidos TXT from SRI is often `cp1252`/`latin-1` (not UTF-8); `sri_iva/declarar.py` auto-detects encoding.
- Do not put service startup in the update script; deps only (`pip install --user behave pytest`).
