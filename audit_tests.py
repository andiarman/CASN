import collections
import json
import re
from pathlib import Path

items = json.loads(Path("docs/data/sscasn_compact.json").read_text(encoding="utf-8"))["items"]

EXTRA_TEST_PROFILES = [
    (re.compile(r"badan intelijen negara", re.I), None, ["Psikotes Lanjutan", "Kesehatan & Kesamaptaan", "Penelusuran Mental Ideologi", "Wawancara Khusus"]),
    (re.compile(r"kejaksaan", re.I), None, ["Psikotes", "Kesehatan Jiwa & Fisik", "Kesamaptaan / Bela Diri", "Wawancara"]),
    (re.compile(r"kepolisian negara", re.I), None, ["Pemeriksaan Kesehatan", "Psikotes", "Uji Kesamaptaan Jasmani"]),
    (re.compile(r"imigrasi dan pemasyarakatan", re.I), None, ["Tes Kesehatan & Pengamatan Fisik", "Kesamaptaan Jasmani", "Wawancara"]),
    (re.compile(r"kementerian luar negeri", re.I), None, ["Substansi & Bahasa Asing", "Psikotes", "Wawancara Panel"]),
    (re.compile(r"kementerian keuangan|badan pemeriksa keuangan", re.I), None, ["Psikotes / Kompetensi Teknis Tambahan", "Wawancara"]),
    (re.compile(r"badan siber dan sandi negara", re.I), None, ["Psikotes", "Tes Kesehatan & Keamanan", "Wawancara"]),
    (re.compile(r"mahkamah agung", re.I), None, ["Psikotes", "Wawancara"]),
    (re.compile(r"kementerian hukum|hak asasi manusia", re.I), None, ["Wawancara / Praktik Kerja"]),
    (re.compile(r"kementerian agama", re.I), None, ["Praktik Kerja & Moderasi Beragama", "Wawancara"]),
    (re.compile(r"pendidikan tinggi|pendidikan dasar", re.I), re.compile(r"dosen|guru|widyaiswara", re.I), ["Praktik Mengajar / Microteaching (untuk Dosen/Guru)", "Wawancara"]),
    (re.compile(r"kehutanan", re.I), re.compile(r"polisi kehutanan|kebakaran hutan|manggala", re.I), ["Uji Kesamaptaan / Fisik Lapangan"]),
]

summary = collections.Counter()
fisik_hits = collections.Counter()

for r in items:
    inst = r.get("i") or ""
    jab = r.get("j") or ""
    peng = r.get("p") or ""
    tags = set(r.get("t") or [])
    search = f"{jab} {inst} {r.get('l','')} {r.get('d','')} {r.get('k','')} {r.get('desc','')}".lower()

    extra = []
    for rx, jab_rx, lst in EXTRA_TEST_PROFILES:
        if rx.search(inst) and (jab_rx is None or jab_rx.search(jab)):
            for t in lst:
                if t not in extra:
                    extra.append(t)

    if re.search(r"bela diri|tinggi badan|buta warna", search) and not any(re.search(r"kesamaptaan|fisik|kesehatan", t, re.I) for t in extra):
        extra.append("Pemeriksaan Fisik / Kesehatan")
        fisik_hits[(inst, jab)] += 1

    base = 1 if "PPPK" in peng.upper() else 2
    summary[(inst, peng, base + len(extra), tuple(extra))] += 1

print("=== TEST STAGES AUDIT PER INSTANSI x PENGADAAN ===")
for (inst, peng, total, extra), cnt in sorted(summary.items(), key=lambda x: (x[0][0], -x[1])):
    print(f"{cnt:5d} | {inst} | {peng} | {total} tahap | extra={list(extra)}")

if fisik_hits:
    print("\n=== FISIK REGEX FALLBACK HITS ===")
    for k, v in fisik_hits.most_common(15):
        print(f"  {v:4d}x | {k}")
