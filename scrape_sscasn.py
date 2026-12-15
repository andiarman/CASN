import argparse
import asyncio
import csv
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Response, async_playwright

TARGET_URL = "https://sscasn.bkn.go.id/daftar-formasi/"
API_HOST = "api-rekrutmen.bkn.go.id"
API_PATH_PREFIX = "/portal/api/"


def _safe_filename(url: str, index: int) -> str:
    """Create a readable filename stem from an API URL."""
    path = urlparse(url).path.strip("/").replace("/", "_")
    return f"{index:02d}_{path}" if path else f"{index:02d}_response"


def _extract_records(payload: Any) -> list[dict[str, Any]]:
    """Extract a list of record dicts from common API JSON shapes."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("data", "items", "results", "rows", "formasi"):
            val = payload.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
            if isinstance(val, dict):
                nested = _extract_records(val)
                if nested:
                    return nested
    return []


def _export_records_to_csv(records: list[dict[str, Any]], csv_path: Path) -> None:
    """Flatten a list of dicts into a UTF-8 CSV file."""
    if not records:
        return

    fieldnames: list[str] = []
    seen: set[str] = set()
    for row in records:
        for key in row.keys():
            if key not in seen:
                seen.add(key)
                fieldnames.append(key)

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in records:
            flat_row = {
                k: json.dumps(v, ensure_ascii=False)
                if isinstance(v, (dict, list))
                else v
                for k, v in row.items()
            }
            writer.writerow(flat_row)


async def scrape(
    out_dir: Path,
    all_tabs: bool = True,
    headless: bool = True,
    browser_channel: str | None = None,
    export_csv: bool = False,
) -> None:
    captured: dict[str, Any] = {}

    async with async_playwright() as p:
        launch_kwargs: dict[str, Any] = {
            "headless": headless,
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        }
        if browser_channel:
            launch_kwargs["channel"] = browser_channel

        browser = await p.chromium.launch(**launch_kwargs)
        context = await browser.new_context(
            locale="id-ID",
            timezone_id="Asia/Jakarta",
            viewport={"width": 1366, "height": 768},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()

        pending_tasks: set[asyncio.Task[None]] = set()

        async def process_response(response: Response) -> None:
            url = response.url
            if API_HOST not in url or API_PATH_PREFIX not in url:
                return
            if url in captured:
                return

            data: Any = None
            content_type = response.headers.get("content-type", "").lower()
            try:
                if "json" not in content_type:
                    text = await response.text()
                    data = json.loads(text)
                else:
                    data = await response.json()
            except Exception as exc:
                if "evicted" in str(exc).lower() or "no resource" in str(exc).lower():
                    print(
                        f"[*] Respons besar ter-evict dari cache CDP, mengambil ulang via browser fetch: {url}"
                    )
                    try:
                        data = await page.evaluate(
                            "(u) => fetch(u, { credentials: 'include' }).then(r => r.json())",
                            url,
                        )
                    except Exception as fetch_exc:
                        print(f"[!] Gagal fallback fetch dari {url}: {fetch_exc}")
                        return
                else:
                    print(f"[!] Gagal parse JSON dari {url}: {exc}")
                    return

            if url not in captured:
                captured[url] = data
                records = _extract_records(data)
                info = f" ({len(records)} item)" if records else ""
                print(f"[+] Tertangkap: {url}{info}")

        def on_response(response: Response) -> None:
            if API_HOST in response.url and API_PATH_PREFIX in response.url:
                task = asyncio.create_task(process_response(response))
                pending_tasks.add(task)
                task.add_done_callback(pending_tasks.discard)

        page.on("response", on_response)

        print(f"[*] Membuka {TARGET_URL} ...")
        await page.goto(TARGET_URL, wait_until="networkidle", timeout=120_000)
        await page.wait_for_timeout(3_000)

        if all_tabs:
            tabs = page.locator("button[data-tabid]")
            tab_count = await tabs.count()
            event_tabs: list[tuple[str, str, bool]] = []
            for i in range(tab_count):
                tab = tabs.nth(i)
                tab_id = (await tab.get_attribute("data-tabid")) or ""
                if not re.fullmatch(r"[0-9a-fA-F-]{36}", tab_id):
                    continue
                is_pressed = (await tab.get_attribute("aria-pressed")) == "true"
                tab_label = (await tab.inner_text()).strip()
                event_tabs.append((tab_id, tab_label, is_pressed))

            print(f"[*] Ditemukan {len(event_tabs)} tab event seleksi.")

            # Pastikan tab non-aktif diklik dulu, lalu jika tab awal belum tertangkap, klik ulang
            non_active = [(tid, lbl) for tid, lbl, active in event_tabs if not active]
            active_tabs = [(tid, lbl) for tid, lbl, active in event_tabs if active]

            async def click_event_tab(tid: str, lbl: str) -> None:
                tab_loc = page.locator(f'button[data-tabid="{tid}"]').first
                print(f"[*] Mengklik tab: {lbl} ({tid}) ...")
                await tab_loc.scroll_into_view_if_needed()
                try:
                    async with page.expect_response(
                        lambda r, target_id=tid: (
                            API_HOST in r.url
                            and f"/portal/api/spf/{target_id}" in r.url
                            and r.status == 200
                        ),
                        timeout=45_000,
                    ):
                        await tab_loc.click()
                except Exception as exc:
                    print(f"[!] Peringatan saat memuat tab {lbl}: {exc}")
                await page.wait_for_timeout(2_000)

            for tid, lbl in non_active:
                await click_event_tab(tid, lbl)

            for tid, lbl in active_tabs:
                already_captured = any(f"/portal/api/spf/{tid}" in u for u in captured)
                if already_captured:
                    print(f"[*] Tab aktif awal sudah tertangkap: {lbl} ({tid})")
                else:
                    print(f"[*] Tab aktif awal belum tertangkap, memuat ulang: {lbl} ({tid})")
                    await click_event_tab(tid, lbl)

        if pending_tasks:
            await asyncio.gather(*list(pending_tasks), return_exceptions=True)
        await browser.close()

    out_dir.mkdir(parents=True, exist_ok=True)
    for idx, (url, data) in enumerate(captured.items()):
        stem = _safe_filename(url, idx)
        json_path = out_dir / f"{stem}.json"
        json_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (out_dir / f"{stem}.url.txt").write_text(url, encoding="utf-8")

        if export_csv:
            records = _extract_records(data)
            if records:
                csv_path = out_dir / f"{stem}.csv"
                _export_records_to_csv(records, csv_path)
                print(f"[+] CSV diekspor: {csv_path.name} ({len(records)} baris)")

    print(
        f"\n[✓] Selesai! Total {len(captured)} respons API disimpan ke: {out_dir.resolve()}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scraper data formasi SSCASN BKN via Playwright API interception."
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("sscasn_raw"),
        help="Direktori output untuk menyimpan file JSON/CSV (default: sscasn_raw)",
    )
    parser.add_argument(
        "--active-only",
        action="store_true",
        help="Hanya ambil tab seleksi yang aktif saat awal dibuka (tidak klik tab lain).",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Jalankan browser dengan tampilan UI (non-headless).",
    )
    parser.add_argument(
        "--channel",
        type=str,
        default=None,
        choices=["chrome", "msedge"],
        help="Gunakan browser terinstal (chrome atau msedge) tanpa download Chromium.",
    )
    parser.add_argument(
        "--csv",
        action="store_true",
        help="Sekalian ekspor data JSON yang berbentuk list ke file CSV.",
    )
    args = parser.parse_args()

    asyncio.run(
        scrape(
            out_dir=args.out_dir,
            all_tabs=not args.active_only,
            headless=not args.headed,
            browser_channel=args.channel,
            export_csv=args.csv,
        )
    )


if __name__ == "__main__":
    main()
