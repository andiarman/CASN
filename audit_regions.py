import collections
import json
import re
from pathlib import Path

html = Path("docs/index.html").read_text(encoding="utf-8")
m = re.search(r"const REGION_MAP = (\[.*?\]);", html, re.S)
assert m, "REGION_MAP not found"

entries = []
for block in re.finditer(
    r"\{\s*wilayah:\s*'([^']+)',\s*daerah:\s*'([^']+)',\s*keys:\s*\[([^\]]+)\]\s*\}",
    m.group(1),
):
    wilayah, daerah, keys_str = block.group(1), block.group(2), block.group(3)
    keys = re.findall(r"'([^']+)'", keys_str)
    regexes = [re.compile(rf"\b{re.escape(k)}\b", re.I) for k in keys]
    entries.append((wilayah, daerah, regexes))


def match_region_text(txt: str):
    if not txt:
        return None
    for wilayah, daerah, regexes in entries:
        for rx in regexes:
            if rx.search(txt):
                return daerah, wilayah
    return None


def detect_new(lokasi: str, instansi: str):
    segments = [s.strip() for s in re.split(r"[|\t]+", lokasi or "") if s.strip()]
    for seg in reversed(segments):
        hit = match_region_text(seg)
        if hit:
            return hit
    return match_region_text(lokasi) or match_region_text(instansi) or ("Pusat / Unit Utama", "Pusat / Nasional")


items = json.loads(Path("docs/data/sscasn_compact.json").read_text(encoding="utf-8"))["items"]
wilayah_counts = collections.Counter()
missed_kab_kota = collections.Counter()

for r in items:
    l = r.get("l") or ""
    i = r.get("i") or ""
    daerah, wilayah = detect_new(l, i)
    wilayah_counts[wilayah] += 1
    if wilayah == "Pusat / Nasional" and re.search(r"\b(kab\.|kota|prov\.|polda)\b", l, re.I):
        missed_kab_kota[l] += 1

print("=== WILAYAH DISTRIBUTION (30,695 formations) ===")
for w, c in wilayah_counts.most_common():
    print(f"  {c:6d} | {w}")

print(f"\n=== MISSED KAB/KOTA/PROV/POLDA IN PUSAT/NASIONAL ({len(missed_kab_kota)} unique) ===")
for l, c in missed_kab_kota.most_common(30):
    print(f"  {c:4d}x | {l}")
