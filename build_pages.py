import json
from pathlib import Path
from typing import Any

from export_excel import (
    REQUIREMENT_RULES,
    _analyze_persyaratan,
    _format_pendidikan,
    _strip_html,
    load_events_and_formations,
)

BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "sscasn_raw"
DOCS_DIR = BASE_DIR / "docs"
DATA_OUT = DOCS_DIR / "data" / "sscasn_compact.json"


def build_compact_json() -> None:
    datasets = load_events_and_formations(RAW_DIR)
    if not datasets:
        raise SystemExit(f"Tidak ada dataset di {RAW_DIR}")

    req_table: list[dict[str, Any]] = []
    req_index: dict[tuple[str, bool], int] = {}

    events: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []

    for eid, ename, rows in datasets:
        events.append({"id": eid, "nama": ename, "count": len(rows)})
        for raw in rows:
            req_raw = raw.get("persyaratan") or []
            req_info = _analyze_persyaratan(req_raw)

            req_ids: list[int] = []
            for p in req_raw:
                if isinstance(p, dict) and p.get("nama"):
                    clean_nama = _strip_html(str(p["nama"]))
                    mand = p.get("mandatory") == 1
                    key = (clean_nama, mand)
                    if key not in req_index:
                        req_index[key] = len(req_table)
                        req_table.append({"n": clean_nama, "m": 1 if mand else 0})
                    req_ids.append(req_index[key])

            items.append(
                {
                    "id": str(raw.get("id") or ""),
                    "e": eid,
                    "i": str(raw.get("instansi") or "").strip(),
                    "p": str(raw.get("jenis_pengadaan") or "").strip(),
                    "f": str(raw.get("jenis_formasi") or "").strip(),
                    "k": str(raw.get("jabatan_kode") or "").strip(),
                    "j": str(raw.get("nama_jabatan") or "").strip(),
                    "d": _format_pendidikan(raw),
                    "l": str(raw.get("lokasi_formasi") or "").strip(),
                    "n": int(raw.get("jumlah") or 0),
                    "u0": raw.get("usia_min"),
                    "u1": raw.get("usia_max"),
                    "g0": raw.get("penghasilan_min"),
                    "g1": raw.get("penghasilan_max"),
                    "dis": 1 if raw.get("is_disabilitas") else 0,
                    "str": 1 if raw.get("is_butuh_str") else 0,
                    "desc": _strip_html(str(raw.get("jobdesc") or "")),
                    "r": req_ids,
                    "t": [t for t, v in req_info["flags"].items() if v == "Ya"],
                }
            )

    payload = {
        "events": events,
        "req_rules": [name for name, _ in REQUIREMENT_RULES],
        "reqs": req_table,
        "items": items,
    }

    DATA_OUT.parent.mkdir(parents=True, exist_ok=True)
    DATA_OUT.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")

    size_mb = DATA_OUT.stat().st_size / (1024 * 1024)
    print(
        f"[✓] Generated {DATA_OUT} ({len(items)} items, {len(req_table)} unique reqs, {size_mb:.2f} MB)"
    )


if __name__ == "__main__":
    build_compact_json()
