import json
import math
import statistics
from pathlib import Path


def logistic_odds_prob(k: float, n: float, delta_theta: float) -> float:
    """Bradley-Terry / Logistic Odds-Ratio probability strictly in [0, 1]."""
    if n <= 0 or k <= 0:
        return 0.0
    if k >= n:
        return 1.0
    odds_0 = k / (n - k)
    odds_u = odds_0 * math.exp(delta_theta)
    return odds_u / (1.0 + odds_u)


def estimate_competitors(
    kuota: int,
    degree_count: int,
    jenis_formasi: str,
    syarat_tags: list[str],
    is_butuh_str: bool,
    gaji_max: float,
    comp_mult: float = 1.0,
) -> dict[str, float]:
    q = max(1, kuota)
    deg = max(1, degree_count)

    # Calibrated to BKN 2024-2026 macro ratios (11-20:1 avg, 60-120:1 multi-major/central)
    base_ratio = 10.0 + 18.0 * math.log2(1.0 + deg)

    jf = (jenis_formasi or "").upper()
    if jf and jf != "UMUM":
        if "DISABILITAS" in jf:
            base_ratio *= 0.22
        elif "PAPUA" in jf:
            base_ratio *= 0.20
        else:
            base_ratio *= 0.28

    tags = set(syarat_tags)
    if "TOEFL/Bahasa Asing" in tags:
        base_ratio *= 0.52
    if "Sertifikat Keahlian" in tags:
        base_ratio *= 0.58
    if is_butuh_str:
        base_ratio *= 0.55
    if "Belum Menikah" in tags:
        base_ratio *= 0.68
    if "Surat Sehat/Fisik" in tags:
        base_ratio *= 0.88

    if gaji_max > 6_000_000:
        base_ratio *= 1.0 + min(0.65, ((gaji_max - 6_000_000) / 5_000_000) * 0.18)

    n_submit = max(q, round((q ** 0.86) * base_ratio * comp_mult))
    # BKN 2024 MS rate: 2,855,597 / 3,455,125 ≈ 82.65%
    ms_rate = 0.83
    n_ms = max(q, round(n_submit * ms_rate))
    return {
        "n_submit": n_submit,
        "n_ms": n_ms,
        "ratio_ms": n_ms / q,
    }


def run_unit_tests() -> None:
    # 1. Neutral identity: delta_theta = 0 => P(k, n, 0) == k / n
    for k, n in [(1, 20), (3, 20), (5, 100), (10, 10)]:
        p = logistic_odds_prob(k, n, 0.0)
        expected = min(1.0, k / n)
        assert abs(p - expected) < 1e-12, f"Identity failed: {p} != {expected}"

    # 2. Boundedness & Stage dominance: 0 <= P_final <= P_skb <= 1
    for n in [1, 5, 20, 100, 5000]:
        for q in [1, 2, 5, 20]:
            for dt in [-1.2, -0.5, 0.0, 0.5, 1.1]:
                p_fin = logistic_odds_prob(q, n, dt)
                p_skb = logistic_odds_prob(min(n, 3 * q), n, dt)
                assert 0.0 <= p_fin <= p_skb <= 1.0 + 1e-12, (q, n, dt, p_fin, p_skb)

    # 3. Monotonicity
    assert logistic_odds_prob(2, 100, 0.3) > logistic_odds_prob(1, 100, 0.3)
    assert logistic_odds_prob(2, 50, 0.3) > logistic_odds_prob(2, 100, 0.3)
    assert logistic_odds_prob(2, 100, 0.8) > logistic_odds_prob(2, 100, 0.0)

    print("[✓] All mathematical invariant tests passed (identity, bounds, monotonicity).")


def audit_dataset() -> None:
    data_path = Path("docs/data/sscasn_compact.json")
    items = json.loads(data_path.read_text(encoding="utf-8"))["items"]

    ratios = []
    p_finals = []
    p_skbs = []
    for r in items:
        deg = len(r["d"].split("|")) if r.get("d") else 1
        gmax = r.get("g1") or r.get("g0") or 0
        est = estimate_competitors(
            r["n"], deg, r.get("f", ""), r.get("t", []), r.get("str") == 1, gmax
        )
        n_ms = est["n_ms"]
        q = max(1, r["n"])
        p_fin = logistic_odds_prob(q, n_ms, 0.0)
        p_skb = logistic_odds_prob(min(n_ms, 3 * q), n_ms, 0.0)
        assert 0.0 <= p_fin <= p_skb <= 1.0
        ratios.append(est["ratio_ms"])
        p_finals.append(p_fin * 100)
        p_skbs.append(p_skb * 100)

    print(f"[✓] Audited {len(items)} formations:")
    print(f"    Ratio MS (N/Q): median={statistics.median(ratios):.1f}:1, mean={statistics.mean(ratios):.1f}:1, min={min(ratios):.1f}:1, max={max(ratios):.1f}:1")
    print(f"    P_SKB (baseline): median={statistics.median(p_skbs):.1f}%, mean={statistics.mean(p_skbs):.1f}%")
    print(f"    P_Final (baseline): median={statistics.median(p_finals):.2f}%, mean={statistics.mean(p_finals):.2f}%")


if __name__ == "__main__":
    run_unit_tests()
    audit_dataset()
