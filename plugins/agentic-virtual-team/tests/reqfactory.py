"""Documenti dei requisiti minimi per i test (formato di 00 §4)."""
from pathlib import Path

SECTIONS = ["Obiettivi e misure di successo", "Utenti e attori", "Scenari",
            "Requisiti funzionali", "Requisiti non funzionali", "Vincoli", "Fuori ambito",
            "Glossario", "Domande aperte"]

EXAMPLE_REQ = """### REQ-0012 — Esportazione degli ordini in CSV
- **Priorità:** Must            <!-- Must | Should | Could | Won't -->
- **Attori:** amministratore
- **Descrizione:** L'amministratore può esportare gli ordini di un intervallo di date in un file CSV.
- **Criteri di accettazione:**
  - Dato un intervallo con 3 ordini, quando l'amministratore esporta, allora il file contiene 3 righe più l'intestazione.
  - Dato un intervallo senza ordini, quando esporta, allora riceve un file con la sola intestazione.
- **Fonti:** [S:SRC-0007 p.12]
- **Stato:** approvato           <!-- bozza | da chiarire | approvato | rimosso -->
"""

EXAMPLE_NFR = """### NFR-0004 — Tempo di risposta dell'elenco ordini
- **Categoria:** prestazioni     <!-- prestazioni | sicurezza | disponibilità | usabilità | accessibilità | privacy | manutenibilità | portabilità | conformità -->
- **Misura:** 95° percentile ≤ 300 ms con 50 utenti contemporanei
- **Come si verifica:** test di carico k6 in staging
- **Stato:** approvato
"""

DEFAULT_BODIES = {"Glossario": "- **Ordine:** richiesta di acquisto di un cliente.\n"}


def make_requirements(reqs=(EXAMPLE_REQ,), nfrs=(EXAMPLE_NFR,), omit=(), order=None,
                      bodies=None) -> str:
    """Documento completo: `reqs` e `nfrs` sono blocchi di testo; `omit` toglie sezioni;
    `order` è l'elenco dei titoli nell'ordine voluto."""
    contents = {**DEFAULT_BODIES, **(bodies or {})}
    contents["Requisiti funzionali"] = "\n".join(reqs)
    contents["Requisiti non funzionali"] = "\n".join(nfrs)
    parts = []
    for title in (order or SECTIONS):
        if title in omit:
            continue
        parts.append(f"## {title}\n\n{contents.get(title, 'Da completare.')}\n")
    return "# Requisiti\n\n" + "\n".join(parts)


def write_requirements(root: Path, text: str, name: str = "requisiti.md") -> Path:
    path = Path(root) / ".team-memory" / "progetto" / "requisiti" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


TITLES = ["Obiettivo del progetto e stato attuale", "Requisiti principali e loro stato",
          "Architettura scelta e perché", "Decisioni rilevanti in ordine cronologico",
          "Cosa è cambiato rispetto alle decisioni iniziali",
          "Rischi aperti e problemi noti", "Lezioni apprese più importanti", "Prossimi passi"]


def _summary(root, titles=TITLES, extra="", name="riepilogo-progetto.md"):
    body = "".join(f"## {i}. {t}\n\nTesto.\n\n" for i, t in enumerate(titles, 1))
    path = root / "docs" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Riepilogo\n\n" + body + extra, encoding="utf-8")
    return f"docs/{name}"


def make_openapi(paths: dict, **extra) -> dict:
    """Contratto OpenAPI 3.0.3 minimo valido attorno a `paths`; `extra` aggiunge o sostituisce chiavi."""
    doc = {"openapi": "3.0.3", "info": {"title": "API di prova", "version": "1.0.0"},
           "paths": paths}
    doc.update(extra)
    return doc


def make_wave(wave_id: str, depends_on=(), tasks=(), *, exit_check: bool = True, **meta) -> str:
    """File di wave nella forma di 00 §5.2. `tasks` è un elenco di dict con, tutte facoltative:
    `id` (completo; altrimenti `<wave>-Tnn` in ordine), `title`, `creates`, `modifies`, `tests`
    (predefinito: un file di test), `uses`, `produces`, `reqs`, `steps` (predefinito: due passi;
    `[]` = nessun passo). `exit_check=False` toglie il controllo di uscita."""
    import json
    blocks, all_reqs = [], []
    for n, spec in enumerate(tasks, start=1):
        tid = spec.get("id", f"{wave_id}-T{n:02d}")
        reqs = list(spec.get("reqs", []))
        all_reqs += reqs
        tests = spec.get("tests", [f"tests/test_{tid.lower().replace('-', '_')}.py"])
        files = [f"crea `{p}`" for p in spec.get("creates", [f"src/{tid.lower()}.py"])]
        files += [f"modifica `{p}`" for p in spec.get("modifies", [])]
        files += [f"test `{p}`" for p in tests]
        lines = [f"### {tid}: {spec.get('title', 'Titolo')}",
                 "- **Agente:** BackendEngineer · **Complessità stimata:** 0.35 · **Modello proposto:** sonnet",
                 f"- **File:** {'; '.join(files)}",
                 "- **Interfacce:**"]
        if spec.get("uses"):
            lines.append("  - Usa: " + ", ".join(spec["uses"]))
        if spec.get("produces"):
            lines.append("  - Produce: " + ", ".join(spec["produces"]))
        lines.append(f"- **Requisiti:** {', '.join(reqs) or 'nessuno'}")
        lines.append("")
        steps = spec.get("steps", ["scrivere il test", "implementare"])
        lines += [f"- [ ] Passo {i}: {s}" for i, s in enumerate(steps, 1)]
        blocks.append("\n".join(lines))
    head = {"schema_version": 1, "type": "wave", "id": wave_id, "name": "prova",
            "depends_on": list(depends_on),
            "requirements": sorted(set(all_reqs)), "max_parallel": 3, "status": "planned"}
    head.update(meta)
    front = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in head.items())
    body = f"---\n{front}\n---\n\n## Obiettivo\nProva.\n\n## Riceve dalle wave precedenti\n\n"
    body += "## Focus di revisione\n- caso limite\n\n" + "\n\n".join(blocks) + "\n"
    if exit_check:
        body += "\n## Controllo di uscita\n- tutti i test verdi\n"
    return body


def write_wave(root: Path, name: str, text: str) -> Path:
    path = Path(root) / "docs" / "waves" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
