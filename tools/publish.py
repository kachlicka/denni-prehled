#!/usr/bin/env python3
"""Zkontroluje vydání, sestaví EPUB a připraví ho ke stažení do čtečky.

Použití (z kořene repozitáře):  python3 tools/publish.py editions/RRRR-MM-DD.json

Vytvoří editions/RRRR-MM-DD.epub, přepíše latest.epub a index.json a smaže
vydání nad limit KEEP. Do gitu nic neposílá.
"""
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from make_epub import build  # noqa: E402

RAW = "https://raw.githubusercontent.com/kachlicka/denni-prehled/main"
KEEP = 30
MAX_BYTES = 1024 * 1024  # čtečka při uspání větší soubor nestáhne


def fail(msg):
    sys.exit(f"CHYBA: {msg}")


def check(spec, day):
    for key in ("title", "subtitle", "id", "date", "sections"):
        if not spec.get(key):
            fail(f"chybí pole '{key}'")
    if spec["date"] != day:
        fail(f"date {spec['date']} neodpovídá názvu souboru {day}")
    items = 0
    for sec in spec["sections"]:
        if not sec.get("title") or not sec.get("items"):
            fail(f"prázdná sekce: {sec.get('title')!r} (vynech ji)")
        for it in sec["items"]:
            items += 1
            if not it.get("title") or not it.get("text"):
                fail(f"položka bez titulku nebo textu v sekci {sec['title']}")
            if not it.get("sources"):
                fail(f"položka bez zdroje: {it['title']}")
            for s in it["sources"]:
                if not s.get("name") or not re.match(r"https://\S+$", s.get("url", "")):
                    fail(f"neplatný zdroj u: {it['title']}")
    return items


def epubcheck(path):
    try:
        from epubcheck import EpubCheck
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", "epubcheck"], check=False)
        try:
            from epubcheck import EpubCheck
        except ImportError:
            print("VAROVÁNÍ: epubcheck není k dispozici, kontrola EPUBu přeskočena")
            return
    res = EpubCheck(str(path))
    if not res.valid:
        for m in res.messages:
            print(m.level, m.id, m.location, m.message)
        fail("EPUB neprošel validací")


def main():
    if len(sys.argv) != 2:
        fail("zadej cestu k editions/RRRR-MM-DD.json")
    src = Path(sys.argv[1]).resolve()
    day = src.stem
    date.fromisoformat(day)
    spec = json.loads(src.read_text(encoding="utf-8"))
    items = check(spec, day)

    index_path = ROOT / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {"editions": []}
    latest = ROOT / "latest.epub"
    others = [e for e in index["editions"] if e["id"] != day]

    # CrossPoint rozlišuje přepsanou knihu jen podle cesty a velikosti. Stejná
    # velikost by na čtečce ukázala text staršího vydání.
    used = {e["size"] for e in index["editions"]}
    if latest.exists():
        used.add(latest.stat().st_size)
    out = src.with_suffix(".epub")
    pad = 0
    build(spec, out, pad)
    while out.stat().st_size in used:
        pad += 1
        build(spec, out, pad)
    size = out.stat().st_size
    if size > MAX_BYTES:
        fail(f"EPUB má {size} bajtů, limit je {MAX_BYTES}")
    epubcheck(out)

    sections = ", ".join(s["title"] for s in spec["sections"])
    editions = sorted(
        others + [{"id": day, "title": spec["subtitle"], "summary": sections, "url": f"{RAW}/editions/{day}.epub", "size": size}],
        key=lambda e: e["id"], reverse=True)
    for old in editions[KEEP:]:
        for ext in (".epub", ".json"):
            (src.parent / (old["id"] + ext)).unlink(missing_ok=True)
    editions = editions[:KEEP]
    index_path.write_text(json.dumps({"editions": editions}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if editions[0]["id"] == day:
        shutil.copyfile(out, latest)
    print(f"OK {day}: {items} položek, {size} bajtů, výplň {pad}, vydání v archivu: {len(editions)}")


if __name__ == "__main__":
    main()
