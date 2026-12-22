#!/usr/bin/env python3
"""Sestaví EPUB (EPUB 3 s EPUB 2 NCX kvůli kompatibilitě) z JSON specifikace vydání.

Použití: python3 make_epub.py vydani.json vystup.epub
"""
import html
import json
import sys
import uuid
import zipfile
from datetime import datetime, timezone

CSS = """
body { margin: 0.4em; line-height: 1.35; }
h1 { font-size: 1.4em; margin: 0.2em 0 0.4em 0; }
h2 { font-size: 1.1em; margin: 1.1em 0 0.3em 0; }
p { margin: 0.3em 0; }
p.src { font-size: 0.85em; margin-bottom: 0.8em; }
p.meta { font-size: 0.9em; }
ul.toc { padding-left: 1.2em; }
hr { border: 0; border-top: 1px solid #000; margin: 1em 0; }
"""


def esc(s):
    return html.escape(s, quote=True)


def xhtml(title, body, lang):
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'lang="{lang}" xml:lang="{lang}">\n'
        f'<head><meta charset="utf-8"/><title>{esc(title)}</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f'<body>\n{body}\n</body>\n</html>\n'
    )


def render_item(item):
    parts = [f'<h2>{esc(item["title"])}</h2>']
    for para in item["text"].split("\n\n"):
        parts.append(f"<p>{esc(para.strip())}</p>")
    links = ", ".join(
        f'<a href="{esc(s["url"])}">{esc(s["name"])}</a>' for s in item.get("sources", [])
    )
    date = f' · {esc(item["date"])}' if item.get("date") else ""
    if links or date:
        parts.append(f'<p class="src">Zdroj: {links}{date}</p>')
    return "\n".join(parts)


def build(spec, out_path, pad=0):
    lang = spec.get("lang", "cs")
    book_id = spec.get("id") or f"urn:uuid:{uuid.uuid4()}"
    title = spec["title"]
    full_title = f'{title} – {spec["subtitle"]}' if spec.get("subtitle") else title
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    chapters = []  # (filename, heading, xhtml)
    # Titulní strana s obsahem
    toc_items = "".join(
        f'<li><a href="s{i + 1}.xhtml">{esc(sec["title"])}</a></li>'
        for i, sec in enumerate(spec["sections"])
    )
    intro = f'<p class="meta">{esc(spec["intro"])}</p>' if spec.get("intro") else ""
    title_body = (
        f'<h1>{esc(title)}</h1>\n'
        f'<p class="meta">{esc(spec.get("subtitle", ""))}</p>\n{intro}\n'
        f'<ul class="toc">{toc_items}</ul>'
    )
    if spec.get("quiet"):
        title_body += f'\n<hr/>\n<p class="meta">{esc(spec["quiet"])}</p>'
    chapters.append(("title.xhtml", title, xhtml(full_title, title_body, lang)))

    for i, sec in enumerate(spec["sections"]):
        body = f'<h1>{esc(sec["title"])}</h1>\n' + "\n".join(render_item(it) for it in sec["items"])
        chapters.append((f"s{i + 1}.xhtml", sec["title"], xhtml(sec["title"], body, lang)))

    if spec.get("footer"):
        body = f'<h1>O vydání</h1>\n<p>{esc(spec["footer"])}</p>'
        chapters.append(("about.xhtml", "O vydání", xhtml("O vydání", body, lang)))

    # nav.xhtml (EPUB 3)
    nav_items = "".join(f'<li><a href="{f}">{esc(h)}</a></li>' for f, h, _ in chapters)
    nav = xhtml(
        "Obsah",
        f'<nav epub:type="toc" id="toc"><h1>Obsah</h1><ol>{nav_items}</ol></nav>',
        lang,
    )

    # toc.ncx (EPUB 2 fallback)
    nav_points = "".join(
        f'<navPoint id="np{n}" playOrder="{n}"><navLabel><text>{esc(h)}</text></navLabel>'
        f'<content src="{f}"/></navPoint>'
        for n, (f, h, _) in enumerate(chapters, start=1)
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{esc(book_id)}"/></head>'
        f'<docTitle><text>{esc(full_title)}</text></docTitle>'
        f'<navMap>{nav_points}</navMap></ncx>\n'
    )

    manifest = "".join(
        f'<item id="c{n}" href="{f}" media-type="application/xhtml+xml"/>'
        for n, (f, _, _) in enumerate(chapters, start=1)
    )
    spine = "".join(f'<itemref idref="c{n}"/>' for n in range(1, len(chapters) + 1))
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="bookid">{esc(book_id)}</dc:identifier>'
        f'<dc:title>{esc(full_title)}</dc:title>'
        f'<dc:language>{lang}</dc:language>'
        f'<dc:creator>{esc(spec.get("creator", "Claude"))}</dc:creator>'
        f'<dc:date>{esc(spec["date"])}</dc:date>'
        f'<meta property="dcterms:modified">{modified}</meta>'
        '</metadata><manifest>'
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        '<item id="css" href="style.css" media-type="text/css"/>'
        f'{manifest}</manifest><spine toc="ncx">{spine}</spine></package>\n'
    )

    container = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>\n'
    )

    with zipfile.ZipFile(out_path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", nav, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/toc.ncx", ncx, compress_type=zipfile.ZIP_DEFLATED)
        # Neskomprimované, aby výplň měnila velikost souboru přesně o `pad` bajtů.
        z.writestr("OEBPS/style.css", CSS + "/*" + "." * pad + "*/\n", compress_type=zipfile.ZIP_STORED)
        for f, _, content in chapters:
            z.writestr(f"OEBPS/{f}", content, compress_type=zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as fh:
        build(json.load(fh), sys.argv[2])
    print("OK", sys.argv[2])
