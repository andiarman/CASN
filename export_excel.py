import argparse
import collections
import json
import re
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HTML_TAG_RE = re.compile(r"<[^>]+>")

REQUIREMENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("TOEFL/Bahasa Asing", re.compile(r"toefl|ielts|toeic|bahasa inggris|bahasa asing|bahasa spanyol|bahasa prancis", re.I)),
    ("SKCK", re.compile(r"skck|catatan kepolisian", re.I)),
    ("Surat Sehat/Fisik", re.compile(r"surat keterangan sehat|keterangan dokter|tinggi badan|berat badan|buta warna", re.I)),
    ("Akreditasi", re.compile(r"akreditasi", re.I)),
    ("Sertifikat Keahlian", re.compile(r"sertifikat kompetensi|sertifikat bst|ankapin|atkapin|sertifikat keterampilan|sertifikat sumber daya|bela diri", re.I)),
    ("Belum Menikah", re.compile(r"belum pernah menikah|belum menikah", re.I)),
    ("Kesediaan Penempatan", re.compile(r"kesediaan penempatan|bertempat tinggal", re.I)),
    ("Cum Laude", re.compile(r"cum\s*laude|lulusan terbaik", re.I)),
    ("Asli Papua/Desa", re.compile(r"kepala suku|asli.*papua|akta kelahiran", re.I)),
]


def _clean(val: Any) -> Any:
    """Strip XML-illegal control characters from strings for Excel."""
    if isinstance(val, str):
        return ILLEGAL_CHARACTERS_RE.sub("", val)
    return val


def _strip_html(text: str) -> str:
    """Remove simple HTML tags like <b>...</b> and normalize whitespace."""
    return " ".join(HTML_TAG_RE.sub("", text).split())


def _analyze_persyaratan(items: Any) -> dict[str, Any]:
    """Extract counts, filterable category flags, tags, and clean full text."""
    if not isinstance(items, list) or not items:
        return {
            "total": 0,
            "wajib": 0,
            "opsional": 0,
            "tags": "",
            "flags": {name: "Tidak" for name, _ in REQUIREMENT_RULES},
            "full_text": "",
        }

    wajib = 0
    opsional = 0
    lines: list[str] = []
    matched_tags: list[str] = []
    seen_tags: set[str] = set()
    flags: dict[str, str] = {name: "Tidak" for name, _ in REQUIREMENT_RULES}

    for idx, item in enumerate(items, start=1):
        if isinstance(item, dict):
            raw_nama = str(item.get("nama") or "").strip()
            nama = _strip_html(raw_nama)
            mandatory = item.get("mandatory")
            if mandatory == 1:
                wajib += 1
                tag = "[Wajib] "
            elif mandatory == 0:
                opsional += 1
                tag = "[Opsional] "
            else:
                tag = ""
            if nama:
                lines.append(f"{idx}. {tag}{nama}")
                for rule_name, pattern in REQUIREMENT_RULES:
                    if pattern.search(nama):
                        flags[rule_name] = "Ya"
                        if rule_name not in seen_tags:
                            seen_tags.add(rule_name)
                            matched_tags.append(rule_name)
        elif item:
            text = _strip_html(str(item))
            lines.append(f"{idx}. {text}")

    return {
        "total": len(lines),
        "wajib": wajib,
        "opsional": opsional,
        "tags": "; ".join(matched_tags),
        "flags": flags,
        "full_text": "\n".join(lines),
    }


def _format_persyaratan(items: Any) -> str:
    """Format list of persyaratan dicts into a readable numbered string."""
    if not isinstance(items, list) or not items:
        return ""
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        if isinstance(item, dict):
            nama = str(item.get("nama") or "").strip()
            mandatory = item.get("mandatory")
            tag = "[Wajib] " if mandatory == 1 else ("[Opsional] " if mandatory == 0 else "")
            if nama:
                lines.append(f"{idx}. {tag}{nama}")
        elif item:
            lines.append(f"{idx}. {item}")
    return "\n".join(lines)


def _format_pendidikan(row: dict[str, Any]) -> str:
    nama = row.get("nama_pendidikan")
    group = row.get("group_pendidikan")
    if isinstance(nama, list):
        nama_str = ", ".join(str(x) for x in nama if x)
    else:
        nama_str = str(nama or "").strip()
    if isinstance(group, list):
        group_str = ", ".join(str(x) for x in group if x)
    else:
        group_str = str(group or "").strip()

    if nama_str and group_str and group_str not in nama_str:
        return f"{group_str}: {nama_str}"
    return nama_str or group_str


def _safe_sheet_name(name: str, used: set[str]) -> str:
    """Make an Excel-safe sheet name (<= 31 chars, unique, no invalid chars)."""
    for ch in r'[]:*?/\\':
        name = name.replace(ch, " ")
    name = " ".join(name.split())
    # Shorten common prefix for readability
    name = name.replace("Seleksi CASN ", "").strip()
    base = name[:31] or "Sheet"
    candidate = base
    counter = 2
    while candidate in used:
        suffix = f" ({counter})"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        counter += 1
    used.add(candidate)
    return candidate


def load_events_and_formations(raw_dir: Path) -> list[tuple[str, str, list[dict[str, Any]]]]:
    """Load unique spf datasets from raw_dir, ordered by event list if available."""
    event_order: list[tuple[str, str]] = []
    event_file = raw_dir / "00_portal_api_event.json"
    if event_file.exists():
        raw_events = json.loads(event_file.read_text(encoding="utf-8"))
        items = raw_events.get("data", []) if isinstance(raw_events, dict) else raw_events
        if isinstance(items, list):
            for ev in items:
                if isinstance(ev, dict) and ev.get("id"):
                    event_order.append((str(ev["id"]), str(ev.get("nama") or ev["id"])))

    datasets_by_id: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    for json_path in sorted(raw_dir.glob("*_portal_api_spf_*.json")):
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        rows = payload.get("data", []) if isinstance(payload, dict) else payload
        if not isinstance(rows, list) or not rows:
            continue
        first = rows[0]
        event_id = str(first.get("event_id") or json_path.stem.split("_")[-1])
        event_name = str(first.get("nama_event") or event_id)
        # Keep the latest / largest dataset for each event_id
        if event_id not in datasets_by_id or len(rows) >= len(datasets_by_id[event_id][1]):
            datasets_by_id[event_id] = (event_name, rows)

    ordered: list[tuple[str, str, list[dict[str, Any]]]] = []
    seen: set[str] = set()
    for eid, ename in event_order:
        if eid in datasets_by_id:
            actual_name, rows = datasets_by_id[eid]
            ordered.append((eid, actual_name or ename, rows))
            seen.add(eid)
    for eid, (ename, rows) in datasets_by_id.items():
        if eid not in seen:
            ordered.append((eid, ename, rows))
    return ordered


def build_excel(raw_dir: Path, output_path: Path) -> None:
    datasets = load_events_and_formations(raw_dir)
    if not datasets:
        raise SystemExit(f"Tidak ada file *_portal_api_spf_*.json di {raw_dir}")

    wb = Workbook(write_only=True)
    used_sheets: set[str] = set()

    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # 1. Sheet Rekap
    ws_rekap = wb.create_sheet(title=_safe_sheet_name("Rekap", used_sheets))
    ws_rekap.freeze_panes = "A2"
    rekap_cols = [
        ("No", 6),
        ("Nama Seleksi / Event", 42),
        ("Total Formasi", 16),
        ("Total Kebutuhan", 18),
        ("Jumlah Instansi", 18),
        ("Jenis Pengadaan", 32),
        ("Nama Sheet", 28),
    ]
    for idx, (_, width) in enumerate(rekap_cols, start=1):
        ws_rekap.column_dimensions[get_column_letter(idx)].width = width

    rekap_header_cells = []
    for title, _ in rekap_cols:
        c = WriteOnlyCell(ws_rekap, value=title)
        c.font = header_font
        c.fill = header_fill
        c.alignment = header_align
        rekap_header_cells.append(c)
    ws_rekap.append(rekap_header_cells)

    # Pre-compute sheet names and summary rows
    sheet_entries: list[tuple[str, str, list[dict[str, Any]]]] = []
    for idx, (_, event_name, rows) in enumerate(datasets, start=1):
        sname = _safe_sheet_name(event_name, used_sheets)
        sheet_entries.append((sname, event_name, rows))

        total_kebutuhan = sum(int(r.get("jumlah") or 0) for r in rows)
        instansi_count = len({r.get("instansi") for r in rows if r.get("instansi")})
        pengadaan_list = sorted(
            {str(r.get("jenis_pengadaan")) for r in rows if r.get("jenis_pengadaan")}
        )
        ws_rekap.append(
            [
                idx,
                event_name,
                len(rows),
                total_kebutuhan,
                instansi_count,
                ", ".join(pengadaan_list),
                sname,
            ]
        )

    # 2. Sheet per Event Seleksi
    data_cols = [
        ("No", 7),
        ("Instansi", 34),
        ("Jenis Pengadaan", 18),
        ("Jenis Formasi", 22),
        ("Nama Jabatan", 38),
        ("Kode Jabatan", 16),
        ("Kualifikasi Pendidikan", 36),
        ("Lokasi Formasi", 32),
        ("Kebutuhan", 12),
        ("Usia Min", 10),
        ("Usia Max", 10),
        ("Gaji Min", 14),
        ("Gaji Max", 14),
        ("Disabilitas", 12),
        ("Butuh STR", 12),
        ("Jumlah Syarat", 13),
        ("Syarat Wajib", 13),
        ("Syarat Opsional", 14),
        ("Tag Syarat Khusus", 32),
        ("Syarat TOEFL/B.Asing", 20),
        ("Syarat SKCK", 14),
        ("Syarat Surat Sehat", 18),
        ("Syarat Akreditasi", 16),
        ("Syarat Sertifikat Keahlian", 24),
        ("Syarat Belum Menikah", 20),
        ("Syarat Penempatan", 18),
        ("Deskripsi Pekerjaan", 40),
        ("Persyaratan Administrasi (Lengkap)", 60),
    ]

    unique_reqs: collections.Counter[str] = collections.Counter()

    for sname, event_name, rows in sheet_entries:
        print(f"[*] Menulis sheet '{sname}' ({len(rows)} baris)...")
        ws = wb.create_sheet(title=sname)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(data_cols))}{len(rows) + 1}"

        for idx, (_, width) in enumerate(data_cols, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width

        header_cells = []
        for title, _ in data_cols:
            c = WriteOnlyCell(ws, value=title)
            c.font = header_font
            c.fill = header_fill
            c.alignment = header_align
            header_cells.append(c)
        ws.append(header_cells)

        for idx, r in enumerate(rows, start=1):
            req_items = r.get("persyaratan") or []
            for p in req_items:
                if isinstance(p, dict) and p.get("nama"):
                    unique_reqs[_strip_html(str(p["nama"]))] += 1

            req_info = _analyze_persyaratan(req_items)
            flags = req_info["flags"]
            ws.append(
                [
                    _clean(x)
                    for x in (
                        idx,
                        r.get("instansi") or "",
                        r.get("jenis_pengadaan") or "",
                        r.get("jenis_formasi") or "",
                        r.get("nama_jabatan") or "",
                        r.get("jabatan_kode") or "",
                        _format_pendidikan(r),
                        r.get("lokasi_formasi") or "",
                        r.get("jumlah"),
                        r.get("usia_min"),
                        r.get("usia_max"),
                        r.get("penghasilan_min"),
                        r.get("penghasilan_max"),
                        r.get("is_disabilitas"),
                        r.get("is_butuh_str"),
                        req_info["total"],
                        req_info["wajib"],
                        req_info["opsional"],
                        req_info["tags"],
                        flags["TOEFL/Bahasa Asing"],
                        flags["SKCK"],
                        flags["Surat Sehat/Fisik"],
                        flags["Akreditasi"],
                        flags["Sertifikat Keahlian"],
                        flags["Belum Menikah"],
                        flags["Kesediaan Penempatan"],
                        str(r.get("jobdesc") or "").strip(),
                        req_info["full_text"],
                    )
                ]
            )

    # 3. Sheet Daftar Persyaratan (referensi semua teks syarat unik)
    ws_req = wb.create_sheet(title=_safe_sheet_name("Daftar Persyaratan", used_sheets))
    ws_req.freeze_panes = "A2"
    ws_req.auto_filter.ref = f"A1:D{len(unique_reqs) + 1}"
    req_cols = [
        ("No", 6),
        ("Jumlah Formasi", 16),
        ("Kategori / Tag", 28),
        ("Teks Persyaratan Administrasi", 90),
    ]
    for idx, (_, width) in enumerate(req_cols, start=1):
        ws_req.column_dimensions[get_column_letter(idx)].width = width
    req_header_cells = []
    for title, _ in req_cols:
        c = WriteOnlyCell(ws_req, value=title)
        c.font = header_font
        c.fill = header_fill
        c.alignment = header_align
        req_header_cells.append(c)
    ws_req.append(req_header_cells)

    for idx, (req_text, count) in enumerate(unique_reqs.most_common(), start=1):
        tags = [name for name, pat in REQUIREMENT_RULES if pat.search(req_text)]
        ws_req.append(
            [_clean(idx), count, ", ".join(tags) if tags else "Umum", _clean(req_text)]
        )

    wb.save(output_path)
    print(f"\n[✓] Spreadsheet selesai dibuat: {output_path.resolve()}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Konversi JSON hasil scrape SSCASN menjadi file Excel (.xlsx)."
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=Path("sscasn_raw"),
        help="Folder berisi JSON mentah hasil scrape_sscasn.py (default: sscasn_raw)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("sscasn_formasi_2026.xlsx"),
        help="Path file Excel output (default: sscasn_formasi_2026.xlsx)",
    )
    args = parser.parse_args()
    build_excel(args.raw_dir, args.out)


if __name__ == "__main__":
    main()
