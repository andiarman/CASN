import argparse
import collections
import csv
import io
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from export_excel import (
    REQUIREMENT_RULES,
    _analyze_persyaratan,
    _format_pendidikan,
    _strip_html,
    load_events_and_formations,
)

BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "sscasn_raw"
STATIC_DIR = BASE_DIR / "static"

STORE: dict[str, Any] = {
    "records": [],
    "by_id": {},
    "meta": {},
}


def _normalize_record(raw: dict[str, Any], event_id: str, event_name: str) -> dict[str, Any]:
    req_raw = raw.get("persyaratan") or []
    req_info = _analyze_persyaratan(req_raw)
    pendidikan = _format_pendidikan(raw)
    instansi = str(raw.get("instansi") or "").strip()
    nama_jabatan = str(raw.get("nama_jabatan") or "").strip()
    lokasi = str(raw.get("lokasi_formasi") or "").strip()
    kode = str(raw.get("jabatan_kode") or "").strip()
    jobdesc = _strip_html(str(raw.get("jobdesc") or ""))

    persyaratan_list = []
    for p in req_raw:
        if isinstance(p, dict) and p.get("nama"):
            persyaratan_list.append(
                {
                    "nama": _strip_html(str(p["nama"])),
                    "mandatory": p.get("mandatory") == 1,
                }
            )

    search_blob = " ".join(
        [nama_jabatan, instansi, lokasi, pendidikan, kode, jobdesc]
    ).lower()

    return {
        "id": str(raw.get("id") or ""),
        "event_id": event_id,
        "nama_event": event_name,
        "instansi": instansi,
        "jenis_pengadaan": str(raw.get("jenis_pengadaan") or "").strip(),
        "jenis_formasi": str(raw.get("jenis_formasi") or "").strip(),
        "jabatan_kode": kode,
        "nama_jabatan": nama_jabatan,
        "pendidikan": pendidikan,
        "lokasi_formasi": lokasi,
        "jumlah": int(raw.get("jumlah") or 0),
        "usia_min": raw.get("usia_min"),
        "usia_max": raw.get("usia_max"),
        "penghasilan_min": raw.get("penghasilan_min"),
        "penghasilan_max": raw.get("penghasilan_max"),
        "is_disabilitas": raw.get("is_disabilitas"),
        "is_butuh_str": raw.get("is_butuh_str"),
        "jobdesc": jobdesc,
        "persyaratan": persyaratan_list,
        "syarat_total": req_info["total"],
        "syarat_wajib": req_info["wajib"],
        "syarat_opsional": req_info["opsional"],
        "syarat_tags": [t for t, v in req_info["flags"].items() if v == "Ya"],
        "_search": search_blob,
    }


def _load_data() -> None:
    datasets = load_events_and_formations(RAW_DIR)
    records: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}

    events_meta = []
    instansi_counts: collections.Counter[str] = collections.Counter()
    pengadaan_counts: collections.Counter[str] = collections.Counter()
    formasi_counts: collections.Counter[str] = collections.Counter()
    tag_counts: collections.Counter[str] = collections.Counter()

    for eid, ename, rows in datasets:
        events_meta.append({"id": eid, "nama": ename, "count": len(rows)})
        for raw in rows:
            rec = _normalize_record(raw, eid, ename)
            records.append(rec)
            if rec["id"]:
                by_id[rec["id"]] = rec
            if rec["instansi"]:
                instansi_counts[rec["instansi"]] += 1
            if rec["jenis_pengadaan"]:
                pengadaan_counts[rec["jenis_pengadaan"]] += 1
            if rec["jenis_formasi"]:
                formasi_counts[rec["jenis_formasi"]] += 1
            for t in rec["syarat_tags"]:
                tag_counts[t] += 1

    STORE["records"] = records
    STORE["by_id"] = by_id
    STORE["meta"] = {
        "total_records": len(records),
        "total_kebutuhan": sum(r["jumlah"] for r in records),
        "events": events_meta,
        "instansi": [
            {"nama": k, "count": v}
            for k, v in sorted(instansi_counts.items(), key=lambda x: (-x[1], x[0]))
        ],
        "jenis_pengadaan": [
            {"nama": k, "count": v}
            for k, v in sorted(pengadaan_counts.items(), key=lambda x: (-x[1], x[0]))
        ],
        "jenis_formasi": [
            {"nama": k, "count": v}
            for k, v in sorted(formasi_counts.items(), key=lambda x: (-x[1], x[0]))
        ],
        "requirement_tags": [
            {"nama": name, "count": tag_counts[name]}
            for name, _ in REQUIREMENT_RULES
        ],
    }


def _filter_records(params: dict[str, str]) -> list[dict[str, Any]]:
    q_terms = [t for t in params.get("q", "").strip().lower().split() if t]
    event_id = params.get("event_id", "")
    instansi = params.get("instansi", "")
    jenis_pengadaan = params.get("jenis_pengadaan", "")
    jenis_formasi = params.get("jenis_formasi", "")
    pend_terms = [t for t in params.get("pendidikan", "").strip().lower().split() if t]
    lok_terms = [t for t in params.get("lokasi", "").strip().lower().split() if t]

    umur_raw = params.get("umur", "").strip()
    umur = int(umur_raw) if umur_raw.isdigit() else None

    gaji_raw = params.get("gaji_min", "").strip()
    gaji_min = int(gaji_raw) if gaji_raw.isdigit() else None

    disabilitas = params.get("disabilitas", "all")
    butuh_str = params.get("butuh_str", "all")
    inc_tags = {t.strip() for t in params.get("req_include", "").split(",") if t.strip()}
    exc_tags = {t.strip() for t in params.get("req_exclude", "").split(",") if t.strip()}

    res = []
    for r in STORE["records"]:
        if event_id and r["event_id"] != event_id:
            continue
        if instansi and r["instansi"] != instansi:
            continue
        if jenis_pengadaan and r["jenis_pengadaan"] != jenis_pengadaan:
            continue
        if jenis_formasi and r["jenis_formasi"] != jenis_formasi:
            continue
        if umur is not None:
            umin = r["usia_min"]
            umax = r["usia_max"]
            if umin is not None and umur < umin:
                continue
            if umax is not None and umur > umax:
                continue
        if gaji_min is not None and gaji_min > 0:
            gmax = r["penghasilan_max"] or r["penghasilan_min"] or 0
            if gmax < gaji_min:
                continue
        if disabilitas == "yes" and not r["is_disabilitas"]:
            continue
        if disabilitas == "no" and r["is_disabilitas"]:
            continue
        if butuh_str == "yes" and not r["is_butuh_str"]:
            continue
        if butuh_str == "no" and r["is_butuh_str"]:
            continue
        if inc_tags:
            rtags = set(r["syarat_tags"])
            if not inc_tags.issubset(rtags):
                continue
        if exc_tags:
            rtags = set(r["syarat_tags"])
            if rtags & exc_tags:
                continue
        if pend_terms:
            p_low = r["pendidikan"].lower()
            if not all(t in p_low for t in pend_terms):
                continue
        if lok_terms:
            l_low = r["lokasi_formasi"].lower()
            if not all(t in l_low for t in lok_terms):
                continue
        if q_terms:
            blob = r["_search"]
            if not all(t in blob for t in q_terms):
                continue
        res.append(r)
    return res


def _sort_records(items: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    if sort == "kebutuhan_desc":
        return sorted(items, key=lambda r: (-r["jumlah"], r["nama_jabatan"]))
    if sort == "gaji_desc":
        return sorted(
            items,
            key=lambda r: (
                -(r["penghasilan_max"] or r["penghasilan_min"] or 0),
                -r["jumlah"],
            ),
        )
    if sort == "syarat_asc":
        return sorted(items, key=lambda r: (r["syarat_total"], -r["jumlah"]))
    if sort == "instansi_asc":
        return sorted(items, key=lambda r: (r["instansi"], r["nama_jabatan"]))
    if sort == "jabatan_asc":
        return sorted(items, key=lambda r: (r["nama_jabatan"], r["instansi"]))
    return items


def _public_item(r: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in r.items() if k != "_search"}


def _records_to_csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    fieldnames = [
        "Nama Event",
        "Instansi",
        "Jenis Pengadaan",
        "Jenis Formasi",
        "Nama Jabatan",
        "Kode Jabatan",
        "Kualifikasi Pendidikan",
        "Lokasi Formasi",
        "Kebutuhan",
        "Usia Min",
        "Usia Max",
        "Gaji Min",
        "Gaji Max",
        "Jumlah Syarat",
        "Tag Syarat Khusus",
        "Persyaratan Administrasi",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for r in rows:
        syarat_txt = " | ".join(
            f"{'[Wajib]' if p['mandatory'] else '[Opsional]'} {p['nama']}"
            for p in r["persyaratan"]
        )
        writer.writerow(
            {
                "Nama Event": r["nama_event"],
                "Instansi": r["instansi"],
                "Jenis Pengadaan": r["jenis_pengadaan"],
                "Jenis Formasi": r["jenis_formasi"],
                "Nama Jabatan": r["nama_jabatan"],
                "Kode Jabatan": r["jabatan_kode"],
                "Kualifikasi Pendidikan": r["pendidikan"],
                "Lokasi Formasi": r["lokasi_formasi"],
                "Kebutuhan": r["jumlah"],
                "Usia Min": r["usia_min"],
                "Usia Max": r["usia_max"],
                "Gaji Min": r["penghasilan_min"],
                "Gaji Max": r["penghasilan_max"],
                "Jumlah Syarat": r["syarat_total"],
                "Tag Syarat Khusus": "; ".join(r["syarat_tags"]),
                "Persyaratan Administrasi": syarat_txt,
            }
        )
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


class SSCASNHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass  # Keep console clean

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_csv(self, data: bytes, filename: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _query_dict(self, query_str: str) -> dict[str, str]:
        parsed = parse_qs(query_str, keep_blank_values=True)
        return {k: v[0] for k, v in parsed.items() if v}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/":
            html_bytes = (STATIC_DIR / "index.html").read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
            return

        if path == "/api/meta":
            self._send_json(STORE["meta"])
            return

        if path == "/api/formasi":
            params = self._query_dict(parsed.query)
            matched = _filter_records(params)
            sorted_items = _sort_records(matched, params.get("sort", "kebutuhan_desc"))

            page = max(1, int(params.get("page", "1") or 1))
            page_size = min(100, max(1, int(params.get("page_size", "25") or 25)))
            total = len(sorted_items)
            total_pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, total_pages)
            start = (page - 1) * page_size
            end = start + page_size

            total_kebutuhan = sum(r["jumlah"] for r in sorted_items)
            inst_counter: collections.Counter[str] = collections.Counter()
            jab_counter: collections.Counter[str] = collections.Counter()
            gaji_vals: list[int] = []

            for r in sorted_items:
                if r["instansi"]:
                    inst_counter[r["instansi"]] += r["jumlah"] or 1
                if r["nama_jabatan"]:
                    jab_counter[r["nama_jabatan"]] += r["jumlah"] or 1
                if r["penghasilan_max"]:
                    gaji_vals.append(int(r["penghasilan_max"]))

            self._send_json(
                {
                    "total": total,
                    "total_kebutuhan": total_kebutuhan,
                    "unique_instansi": len(inst_counter),
                    "avg_gaji_max": int(sum(gaji_vals) / len(gaji_vals)) if gaji_vals else 0,
                    "page": page,
                    "page_size": page_size,
                    "total_pages": total_pages,
                    "top_instansi": [
                        {"nama": k, "total": v} for k, v in inst_counter.most_common(8)
                    ],
                    "top_jabatan": [
                        {"nama": k, "total": v} for k, v in jab_counter.most_common(8)
                    ],
                    "items": [_public_item(r) for r in sorted_items[start:end]],
                }
            )
            return

        if path == "/api/export/csv":
            params = self._query_dict(parsed.query)
            matched = _filter_records(params)
            sorted_items = _sort_records(matched, params.get("sort", "kebutuhan_desc"))
            self._send_csv(_records_to_csv_bytes(sorted_items), "sscasn_filtered.csv")
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/export/bookmarks":
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            ids = body.get("ids", [])
            rows = [STORE["by_id"][i] for i in ids if i in STORE["by_id"]]
            self._send_csv(_records_to_csv_bytes(rows), "sscasn_favorit.csv")
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")


def main() -> None:
    parser = argparse.ArgumentParser(description="SSCASN 2026 Explorer Web Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    _load_data()
    print(f"[*] Loaded {len(STORE['records'])} formasi into memory.")
    server = ThreadingHTTPServer((args.host, args.port), SSCASNHandler)
    print(f"[✓] Server berjalan di http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
