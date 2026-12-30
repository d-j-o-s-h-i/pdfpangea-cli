#!/usr/bin/env python3
"""pdfpangea.py — 100% offline local CLI for pdf pangea (zero network calls).

Designed for developers, power users, and AI agents that want to run PDF
operations locally with clean JSON output (--json).

Dependencies (install locally once):
    pip install pypdf pillow reportlab
Optional (for PDF page rasterization tools like pdf-to-jpg/png/gif, compress, grayscale, compare):
    pip install pypdfium2

Safety rules (for AI agents and scripts):
  - Offline only: this CLI makes no network calls and uploads nothing.
  - Never overwrites an input: if -o/--output resolves to an input file, exit 2.
  - No subprocess / shell execution of any kind.
  - Self-check: `python pdfpangea.py --check` prints JSON and reads/writes no files.
"""
from __future__ import annotations

import argparse
import importlib
import io
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import List, Tuple

VERSION = "2.2.0"

PAGE_SIZES = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
    "legal": (612.0, 1008.0),
    "a5": (419.53, 595.28),
    "a3": (841.89, 1190.55),
}

TOOLS_CATALOG = [
    ("merge", "Merge multiple PDFs into one"),
    ("split", "Split a PDF into individual pages or ranges"),
    ("remove-pages", "Delete specific pages from a PDF"),
    ("extract-pages", "Extract selected pages into a new PDF"),
    ("rotate", "Rotate all or selected PDF pages by 90/180/270 degrees"),
    ("reverse-pdf", "Reverse page order or interleave two PDFs (duplex)"),
    ("crop-pdf", "Trim page margins by points on all/selected pages"),
    ("resize-pdf", "Scale pages cleanly onto A4, Letter, Legal, A5, or A3"),
    ("nup-pdf", "Place 2, 4, 6, or 9 pages onto each sheet"),
    ("flatten-pdf", "Flatten AcroForm fields and interactive annotations"),
    ("watermark", "Stamp diagonal or horizontal text watermark onto pages"),
    ("page-numbers", "Add page numbers to every page"),
    ("header-footer-pdf", "Add custom header/footer text with {page}, {total}, {date}, {filename}"),
    ("pdf-metadata", "Inspect, edit, or completely strip PDF metadata"),
    ("pdf-to-text", "Extract selectable text to UTF-8 .txt"),
    ("text-to-pdf", "Create a clean PDF from .txt or .md text"),
    ("jpg-to-pdf", "Convert JPG/JPEG images into a PDF"),
    ("png-to-pdf", "Convert PNG images into a PDF"),
    ("gif-to-pdf", "Convert animated GIF frames into PDF pages"),
    ("extract-images", "Extract embedded raster images from a PDF"),
    ("pdf-to-jpg", "Render PDF pages to JPG (requires pypdfium2)"),
    ("pdf-to-png", "Render PDF pages to PNG (requires pypdfium2)"),
    ("pdf-to-gif", "Render PDF pages to an animated GIF (requires pypdfium2)"),
    ("compress", "Compress PDF streams or rasterize at lower DPI"),
    ("grayscale-pdf", "Convert PDF pages to grayscale or B&W (requires pypdfium2)"),
    ("compare-pdf", "Page-by-page text diff between two PDFs"),
    ("unlock-pdf", "Decrypt a password-protected or restricted PDF locally"),
    ("images-to-pdf", "Convert JPG, PNG, WebP, BMP, GIF images into one PDF"),
    ("booklet-pdf", "Impose pages into saddle-stitch landscape booklet spreads"),
    ("scan-enhance-pdf", "Whiten scanned paper backgrounds and boost faint text"),
    ("workflow-pdf", "Chain multiple offline PDF steps in one command"),
]


def _need_pypdf():
    try:
        import pypdf
        return pypdf
    except ImportError:
        sys.exit("Missing dependency 'pypdf'. Install with: pip install pypdf")


def _need_pil():
    try:
        from PIL import Image
        return Image
    except ImportError:
        sys.exit("Missing dependency 'Pillow'. Install with: pip install pillow")


def _need_reportlab():
    try:
        from reportlab.pdfgen import canvas
        return canvas
    except ImportError:
        sys.exit("Missing dependency 'reportlab'. Install with: pip install reportlab")


def _parse_pages(spec: str, total: int) -> List[int]:
    """Parse 1-based page spec like '1,3-5,9-' into 0-based indices."""
    if not spec or not spec.strip():
        return list(range(total))
    out: List[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_s, b_s = part.split("-", 1)
            a = int(a_s) if a_s.strip() else 1
            b = int(b_s) if b_s.strip() else total
            step = 1 if a <= b else -1
            for p in range(a, b + step, step):
                if 1 <= p <= total:
                    out.append(p - 1)
        else:
            p = int(part)
            if 1 <= p <= total:
                out.append(p - 1)
    if not out:
        raise ValueError(f"No valid pages matched '{spec}' (document has {total} page(s)).")
    return out


def _render_pages_pil(pdf_path: str, dpi: int = 150) -> List["Image.Image"]:
    try:
        import pypdfium2 as pdfium
    except ImportError:
        sys.exit(
            "This raster tool requires 'pypdfium2' locally (pip install pypdfium2), "
            "or use the browser tool at https://pdfpangea.com (100% offline)."
        )
    doc = pdfium.PdfDocument(pdf_path)
    scale = dpi / 72.0
    imgs = [doc[i].render(scale=scale).to_pil() for i in range(len(doc))]
    doc.close()
    return imgs


def _overlay_pdf(width: float, height: float, draw_fn) -> bytes:
    rl_canvas = _need_reportlab()
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(width, height))
    draw_fn(c)
    c.save()
    return buf.getvalue()


def _hex_rgb(hex_str: str) -> Tuple[float, float, float]:
    s = (hex_str or "#3a2a1f").lstrip("#")
    if len(s) != 6:
        return (0.23, 0.16, 0.12)
    return tuple(int(s[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def _pkg_entry(modname: str, required: bool, version_attr: str = "__version__") -> dict:
    """Lazily probe one optional package; never raise and never touch user files."""
    try:
        mod = importlib.import_module(modname)
    except Exception:
        return {"available": False, "version": None, "required": required}
    version = None
    if modname == "pypdfium2":
        try:
            ver_mod = importlib.import_module("pypdfium2.version")
            version = str(ver_mod.PYPDFIUM_INFO)
        except Exception:
            version = None
    if not version:
        for attr in (version_attr, "Version", "VERSION"):
            val = getattr(mod, attr, None)
            if isinstance(val, str) and val:
                version = val
                break
    return {"available": True, "version": version or "unknown", "required": required}


def cmd_check() -> int:
    """Dependency self-check. Prints JSON only; reads/writes no files itself."""
    specs = [
        ("pypdf", "pypdf", True),
        ("pillow", "PIL", True),
        ("reportlab", "reportlab", True),
        ("pypdfium2", "pypdfium2", False),
        ("cryptography", "cryptography", False),
    ]
    packages = {label: _pkg_entry(mod, req) for label, mod, req in specs}
    ok = all(p["available"] for p in packages.values() if p["required"])
    data = {
        "ok": ok,
        "version": VERSION,
        "python": sys.version.split()[0],
        "packages": packages,
        "offline": True,
        "uploads": False,
        "network_calls": 0,
    }
    print(json.dumps(data, indent=2))
    return 0 if ok else 1


def _resolve_real(path) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))


def _guard_outputs(args) -> None:
    """Refuse to overwrite an input file (exit 2 before writing anything)."""
    out = getattr(args, "output", None)
    if not out:
        return
    inputs = []
    v = getattr(args, "inputs", None)
    if isinstance(v, (list, tuple)):
        inputs.extend(p for p in v if p)
    elif v:
        inputs.append(v)
    v = getattr(args, "input", None)
    if v:
        inputs.append(v)
    out_p = _resolve_real(out)
    for inp in inputs:
        in_p = _resolve_real(inp)
        same = in_p == out_p
        if not same:
            try:
                same = os.path.exists(in_p) and os.path.exists(out_p) and os.path.samefile(in_p, out_p)
            except OSError:
                same = False
        if same:
            print(
                f"Refusing to overwrite input file: output '{out}' is the same file as input '{inp}'. "
                "Choose a different -o/--output path.",
                file=sys.stderr,
            )
            raise SystemExit(2)


def cmd_list(args):
    data = {
        "name": "pdfpangea",
        "version": VERSION,
        "offline": True,
        "uploads": False,
        "tools": [{"id": tid, "description": desc} for tid, desc in TOOLS_CATALOG],
    }
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print(f"pdf pangea offline CLI v{VERSION} ({len(TOOLS_CATALOG)} commands — 100% local, zero uploads)\n")
        for tid, desc in TOOLS_CATALOG:
            print(f"  {tid:20s} {desc}")


def cmd_merge(args):
    pypdf = _need_pypdf()
    writer = pypdf.PdfWriter()
    pages = 0
    for inp in args.inputs:
        reader = pypdf.PdfReader(inp)
        for pg in reader.pages:
            writer.add_page(pg)
            pages += 1
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "merge", "output": args.output, "pages": pages, "files": len(args.inputs)}


def cmd_split(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.input).stem
    written = []
    if args.ranges:
        for idx, chunk in enumerate(args.ranges.split(";"), 1):
            w = pypdf.PdfWriter()
            for pi in _parse_pages(chunk, len(reader.pages)):
                w.add_page(reader.pages[pi])
            dest = out_dir / f"{stem}-part-{idx}.pdf"
            with open(dest, "wb") as f:
                w.write(f)
            written.append(str(dest))
    else:
        for i, pg in enumerate(reader.pages, 1):
            w = pypdf.PdfWriter()
            w.add_page(pg)
            dest = out_dir / f"{stem}-page-{i}.pdf"
            with open(dest, "wb") as f:
                w.write(f)
            written.append(str(dest))
    return {"tool": "split", "outputs": written, "pages": len(reader.pages)}


def cmd_remove_pages(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    drop = set(_parse_pages(args.pages, len(reader.pages)))
    writer = pypdf.PdfWriter()
    for i, pg in enumerate(reader.pages):
        if i not in drop:
            writer.add_page(pg)
    if len(writer.pages) == 0:
        raise ValueError("Cannot remove every page from the PDF.")
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "remove-pages", "output": args.output, "pages": len(writer.pages), "removed": len(drop)}


def cmd_extract_pages(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    keep = _parse_pages(args.pages, len(reader.pages))
    writer = pypdf.PdfWriter()
    for pi in keep:
        writer.add_page(reader.pages[pi])
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "extract-pages", "output": args.output, "pages": len(writer.pages)}


def cmd_rotate(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    target = set(_parse_pages(args.pages, len(reader.pages)))
    writer = pypdf.PdfWriter()
    for i, pg in enumerate(reader.pages):
        if i in target:
            pg.rotate(int(args.angle))
        writer.add_page(pg)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "rotate", "output": args.output, "pages": len(writer.pages), "angle": args.angle}


def cmd_reverse(args):
    pypdf = _need_pypdf()
    writer = pypdf.PdfWriter()
    if args.mode == "interleave":
        if len(args.inputs) < 2:
            raise ValueError("interleave mode requires 2 PDF files (front.pdf back.pdf)")
        r1, r2 = pypdf.PdfReader(args.inputs[0]), pypdf.PdfReader(args.inputs[1])
        p1 = list(r1.pages)
        p2 = list(reversed(r2.pages)) if args.reverse_second else list(r2.pages)
        for i in range(max(len(p1), len(p2))):
            if i < len(p1):
                writer.add_page(p1[i])
            if i < len(p2):
                writer.add_page(p2[i])
    else:
        r = pypdf.PdfReader(args.inputs[0])
        for pg in reversed(r.pages):
            writer.add_page(pg)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "reverse-pdf", "output": args.output, "pages": len(writer.pages), "mode": args.mode}


def cmd_crop(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    target = set(_parse_pages(args.pages, len(reader.pages)))
    writer = pypdf.PdfWriter()
    for i, pg in enumerate(reader.pages):
        if i in target:
            mb = pg.mediabox
            x0 = float(mb.left) + args.left
            y0 = float(mb.bottom) + args.bottom
            x1 = float(mb.right) - args.right
            y1 = float(mb.top) - args.top
            if x1 - x0 < 20 or y1 - y0 < 20:
                raise ValueError(f"Crop margins exceed page {i + 1} dimensions.")
            pg.cropbox.lower_left = (x0, y0)
            pg.cropbox.upper_right = (x1, y1)
            pg.mediabox.lower_left = (x0, y0)
            pg.mediabox.upper_right = (x1, y1)
        writer.add_page(pg)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "crop-pdf", "output": args.output, "pages": len(writer.pages)}


def cmd_resize(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    writer = pypdf.PdfWriter()
    bw, bh = PAGE_SIZES[args.size]
    for pg in reader.pages:
        sw, sh = float(pg.mediabox.width), float(pg.mediabox.height)
        land = (sw > sh) if args.orient == "auto" else (args.orient == "landscape")
        tw, th = (bh, bw) if land else (bw, bh)
        m = max(0.0, args.margin)
        sc = min((tw - 2 * m) / sw, (th - 2 * m) / sh)
        dx = (tw - sw * sc) / 2.0
        dy = (th - sh * sc) / 2.0
        blank = pypdf.PageObject.create_blank_page(width=tw, height=th)
        tr = pypdf.Transformation().scale(sc, sc).translate(dx, dy)
        blank.merge_transformed_page(pg, tr)
        writer.add_page(blank)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "resize-pdf", "output": args.output, "pages": len(writer.pages), "size": args.size}


def cmd_nup(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    writer = pypdf.PdfWriter()
    layouts = {2: (2, 1, True), 4: (2, 2, False), 6: (3, 2, True), 9: (3, 3, False)}
    cols, rows, land = layouts[args.nup]
    bw, bh = PAGE_SIZES[args.sheet]
    sw, sh = (bh, bw) if land else (bw, bh)
    gap = max(0.0, args.gap)
    cw = (sw - gap * (cols + 1)) / cols
    ch = (sh - gap * (rows + 1)) / rows
    per = cols * rows
    src = list(reader.pages)
    for start in range(0, len(src), per):
        sheet = pypdf.PageObject.create_blank_page(width=sw, height=sh)
        for k in range(per):
            if start + k >= len(src):
                break
            pg = src[start + k]
            pw, ph = float(pg.mediabox.width), float(pg.mediabox.height)
            sc = min(cw / pw, ch / ph)
            c, r = k % cols, k // cols
            x = gap + c * (cw + gap) + (cw - pw * sc) / 2.0
            y = sh - gap - (r + 1) * ch - r * gap + (ch - ph * sc) / 2.0
            sheet.merge_transformed_page(pg, pypdf.Transformation().scale(sc, sc).translate(x, y))
        writer.add_page(sheet)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "nup-pdf", "output": args.output, "pages": len(writer.pages), "nup": args.nup}


def cmd_flatten(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    writer = pypdf.PdfWriter()
    writer.append(reader)
    for pg in writer.pages:
        if "/Annots" in pg:
            del pg["/Annots"]
    if "/AcroForm" in writer.root_object:
        del writer.root_object["/AcroForm"]
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "flatten-pdf", "output": args.output, "pages": len(writer.pages)}


def cmd_watermark(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    writer = pypdf.PdfWriter()
    r, g, b = _hex_rgb(args.color)
    alpha = max(0.05, min(1.0, args.opacity / 100.0))
    for pg in reader.pages:
        w, h = float(pg.mediabox.width), float(pg.mediabox.height)
        def draw(c, _w=w, _h=h):
            c.saveState()
            c.setFillColorRGB(r, g, b, alpha=alpha)
            c.setFont("Helvetica-Bold", args.size)
            c.translate(_w / 2.0, _h / 2.0)
            c.rotate(args.angle)
            c.drawCentredString(0, -args.size / 3.0, args.text)
            c.restoreState()
        ov = pypdf.PdfReader(io.BytesIO(_overlay_pdf(w, h, draw))).pages[0]
        writer.add_page(pg).merge_page(ov)  # attach to the writer first (pypdf 7+)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "watermark", "output": args.output, "pages": len(writer.pages)}


def cmd_page_numbers(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    writer = pypdf.PdfWriter()
    total = len(reader.pages)
    margin = 28.0
    for idx, pg in enumerate(reader.pages):
        num = args.start + idx
        if args.fmt == "p":
            txt = f"Page {num}"
        elif args.fmt == "po":
            txt = f"Page {num} of {args.start + total - 1}"
        elif args.fmt == "nn":
            txt = f"{num} / {args.start + total - 1}"
        else:
            txt = str(num)
        w, h = float(pg.mediabox.width), float(pg.mediabox.height)
        y = (h - margin - args.size) if args.pos.startswith("t") else margin
        def draw(c, _w=w, _y=y, _txt=txt):
            c.setFont("Helvetica", args.size)
            c.setFillColorRGB(0.22, 0.16, 0.12)
            if args.pos.endswith("l"):
                c.drawString(margin, _y, _txt)
            elif args.pos.endswith("r"):
                c.drawRightString(_w - margin, _y, _txt)
            else:
                c.drawCentredString(_w / 2.0, _y, _txt)
        ov = pypdf.PdfReader(io.BytesIO(_overlay_pdf(w, h, draw))).pages[0]
        writer.add_page(pg).merge_page(ov)  # attach to the writer first (pypdf 7+)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "page-numbers", "output": args.output, "pages": total}


def cmd_header_footer(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    writer = pypdf.PdfWriter()
    total = len(reader.pages)
    target = set(_parse_pages(args.pages, total))
    today = date.today().isoformat()
    stem = Path(args.input).stem
    r, g, b = _hex_rgb(args.color)

    def fmt(s: str, num: int) -> str:
        return (s or "").replace("{page}", str(num)).replace("{total}", str(total)).replace("{date}", today).replace("{filename}", stem)

    for idx, pg in enumerate(reader.pages):
        out_pg = writer.add_page(pg)
        if idx in target:
            w, h = float(pg.mediabox.width), float(pg.mediabox.height)
            num = idx + 1
            m = args.margin
            def draw(c, _w=w, _h=h, _n=num):
                c.setFont("Helvetica", args.size)
                c.setFillColorRGB(r, g, b)
                yt, yb = _h - m - args.size * 0.8, m
                if args.hl: c.drawString(m, yt, fmt(args.hl, _n))
                if args.hc: c.drawCentredString(_w / 2.0, yt, fmt(args.hc, _n))
                if args.hr: c.drawRightString(_w - m, yt, fmt(args.hr, _n))
                if args.fl: c.drawString(m, yb, fmt(args.fl, _n))
                if args.fc: c.drawCentredString(_w / 2.0, yb, fmt(args.fc, _n))
                if args.fr: c.drawRightString(_w - m, yb, fmt(args.fr, _n))
            ov = pypdf.PdfReader(io.BytesIO(_overlay_pdf(w, h, draw))).pages[0]
            out_pg.merge_page(ov)  # page is already attached to the writer (pypdf 7+)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "header-footer-pdf", "output": args.output, "pages": total}


def cmd_metadata(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    if args.inspect or not args.output:
        meta = {k.lstrip("/"): str(v) for k, v in (reader.metadata or {}).items()}
        return {"tool": "pdf-metadata", "pages": len(reader.pages), "metadata": meta}
    writer = pypdf.PdfWriter()
    writer.append(reader)
    if args.strip:
        writer.add_metadata({"/Title": "", "/Author": "", "/Subject": "", "/Keywords": "", "/Creator": "", "/Producer": ""})
        if "/Metadata" in writer.root_object:
            del writer.root_object["/Metadata"]
    else:
        upd = {}
        for k, attr in [("/Title", "title"), ("/Author", "author"), ("/Subject", "subject"),
                        ("/Keywords", "keywords"), ("/Creator", "creator"), ("/Producer", "producer")]:
            val = getattr(args, attr, None)
            if val is not None:
                upd[k] = val
        if upd:
            writer.add_metadata(upd)
    with open(args.output, "wb") as f:
        writer.write(f)
    return {"tool": "pdf-metadata", "output": args.output, "stripped": bool(args.strip)}


def cmd_pdf_to_text(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    chunks = []
    for i, pg in enumerate(reader.pages, 1):
        chunks.append(f"--- Page {i} ---\n{(pg.extract_text() or '').strip()}")
    text = "\n\n".join(chunks) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        print(text)
    return {"tool": "pdf-to-text", "output": args.output, "pages": len(reader.pages), "chars": len(text)}


def cmd_text_to_pdf(args):
    rl_canvas = _need_reportlab()
    from reportlab.pdfbase.pdfmetrics import stringWidth
    text = Path(args.input).read_text(encoding="utf-8") if args.input else (args.text or "")
    if not text.strip():
        raise ValueError("Provide an input file or --text.")
    pw, ph = PAGE_SIZES[args.size]
    c = rl_canvas.Canvas(args.output, pagesize=(pw, ph))
    m = args.margin
    max_w = pw - 2 * m
    y = ph - m
    pages = 1

    def new_page():
        nonlocal y, pages
        c.showPage()
        y = ph - m
        pages += 1

    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        font, fs = args.font, args.fontsize
        if line.startswith("# "):
            font, fs, line = f"{args.font}-Bold" if args.font != "Times-Roman" else "Times-Bold", fs * 1.55, line[2:]
        elif line.startswith("## "):
            font, fs, line = f"{args.font}-Bold" if args.font != "Times-Roman" else "Times-Bold", fs * 1.25, line[3:]
        elif line.startswith("- ") or line.startswith("* "):
            line = "• " + line[2:]
        if not line:
            y -= fs * 0.7
            if y < m:
                new_page()
            continue
        words = line.split(" ")
        cur = ""
        for w in words:
            cand = (cur + " " + w).strip()
            if stringWidth(cand, font, fs) > max_w and cur:
                if y - fs < m:
                    new_page()
                c.setFont(font, fs)
                c.drawString(m, y - fs, cur)
                y -= fs * 1.38
                cur = w
            else:
                cur = cand
        if cur:
            if y - fs < m:
                new_page()
            c.setFont(font, fs)
            c.drawString(m, y - fs, cur)
            y -= fs * 1.38
    c.save()
    return {"tool": "text-to-pdf", "output": args.output, "pages": pages}


def cmd_images_to_pdf(args):
    Image = _need_pil()
    imgs = []
    for p in args.inputs:
        im = Image.open(p)
        if getattr(im, "is_animated", False) and args.cmd == "gif-to-pdf":
            n = getattr(im, "n_frames", 1)
            step = max(1, getattr(args, "step", 1))
            for i in range(0, n, step):
                im.seek(i)
                imgs.append(im.convert("RGB"))
        else:
            imgs.append(im.convert("RGB"))
    if not imgs:
        raise ValueError("No valid images provided.")
    imgs[0].save(args.output, "PDF", save_all=True, append_images=imgs[1:])
    return {"tool": args.cmd, "output": args.output, "pages": len(imgs)}


def cmd_extract_images(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    idx = 0
    for pi, pg in enumerate(reader.pages, 1):
        for img in getattr(pg, "images", []):
            idx += 1
            ext = Path(img.name).suffix or ".bin"
            dest = out_dir / f"page-{pi}-img-{idx}{ext}"
            dest.write_bytes(img.data)
            saved.append(str(dest))
    return {"tool": "extract-images", "outputs": saved, "count": len(saved)}


def cmd_compress(args):
    pypdf = _need_pypdf()
    reader = pypdf.PdfReader(args.input)
    writer = pypdf.PdfWriter()
    for pg in reader.pages:
        writer.add_page(pg)
    for pg in writer.pages:
        pg.compress_content_streams()
    try:
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)  # pypdf 7+
    except TypeError:
        writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)  # pypdf 5/6
    with open(args.output, "wb") as f:
        writer.write(f)
    before = os.path.getsize(args.input)
    after = os.path.getsize(args.output)
    return {"tool": "compress", "output": args.output, "before_bytes": before, "after_bytes": after}


def cmd_raster_export(args):
    imgs = _render_pages_pil(args.input, dpi=args.dpi)
    out = Path(args.output)
    if args.cmd == "pdf-to-gif":
        ms = max(50, int(args.delay * 1000))
        if args.width:
            imgs = [im.resize((args.width, max(1, int(im.height * args.width / im.width)))) for im in imgs]
        imgs[0].save(out, save_all=True, append_images=imgs[1:], duration=ms, loop=0)
        return {"tool": "pdf-to-gif", "output": str(out), "frames": len(imgs)}
    if args.cmd == "grayscale-pdf":
        conv = []
        for im in imgs:
            g = im.convert("L")
            if args.mode == "bw":
                g = g.point(lambda px: 255 if px > args.threshold else 0, mode="1").convert("L")
            conv.append(g.convert("RGB"))
        conv[0].save(out, "PDF", save_all=True, append_images=conv[1:])
        return {"tool": "grayscale-pdf", "output": str(out), "pages": len(conv)}
    out.mkdir(parents=True, exist_ok=True)
    ext = "png" if args.cmd == "pdf-to-png" else "jpg"
    fmt = "PNG" if ext == "png" else "JPEG"
    stem = Path(args.input).stem
    written = []
    for i, im in enumerate(imgs, 1):
        dest = out / f"{stem}-page-{i}.{ext}"
        im.convert("RGB").save(dest, fmt, quality=getattr(args, "quality", 85))
        written.append(str(dest))
    return {"tool": args.cmd, "outputs": written, "pages": len(written)}


def cmd_compare(args):
    pypdf = _need_pypdf()
    import difflib
    r1, r2 = pypdf.PdfReader(args.first), pypdf.PdfReader(args.second)
    n = max(len(r1.pages), len(r2.pages))
    diffs = []
    for i in range(n):
        t1 = (r1.pages[i].extract_text() or "").splitlines() if i < len(r1.pages) else []
        t2 = (r2.pages[i].extract_text() or "").splitlines() if i < len(r2.pages) else []
        delta = list(difflib.unified_diff(t1, t2, fromfile=f"A:p{i+1}", tofile=f"B:p{i+1}", lineterm=""))
        diffs.append({"page": i + 1, "changed": bool(delta), "diff_lines": len(delta), "unified": delta[:40]})
    return {"tool": "compare-pdf", "pages_compared": n, "changed_pages": sum(1 for d in diffs if d["changed"]), "pages": diffs}


def cmd_unlock(args):
    pypdf = _need_pypdf()
    r = pypdf.PdfReader(args.input)
    if r.is_encrypted:
        res = r.decrypt(args.password or "")
        if not res:
            raise RuntimeError("Could not decrypt PDF with the supplied password.")
    w = pypdf.PdfWriter()
    for p in r.pages:
        w.add_page(p)
    out = Path(args.output)
    with out.open("wb") as fh:
        w.write(fh)
    return {"tool": "unlock-pdf", "output": str(out), "pages": len(w.pages), "bytes": out.stat().st_size}


def cmd_booklet(args):
    pypdf = _need_pypdf()
    import math
    r = pypdf.PdfReader(args.input)
    n = len(r.pages)
    m = max(4, math.ceil(n / 4) * 4)
    box = PAGE_SIZES.get(args.sheet, PAGE_SIZES["a4"])
    sw, sh = max(box), min(box)
    mg = max(0.0, float(args.margin))
    half_w = sw / 2.0 - mg
    avail_h = sh - 2.0 * mg
    w = pypdf.PdfWriter()
    spreads = m // 2
    for k in range(spreads):
        pg = w.add_blank_page(width=sw, height=sh)
        front = (k % 2 == 0)
        li = (m - 1 - k) if front else k
        ri = k if front else (m - 1 - k)
        if args.binding == "rtl":
            li, ri = ri, li
        for idx, x0 in ((li, mg), (ri, sw / 2.0)):
            if idx >= n:
                continue
            sp = r.pages[idx]
            pw, ph = float(sp.mediabox.width), float(sp.mediabox.height)
            sc = min(half_w / pw, avail_h / ph)
            dx = x0 + (half_w - pw * sc) / 2.0
            dy = mg + (avail_h - ph * sc) / 2.0
            tf = pypdf.Transformation().scale(sc, sc).translate(dx, dy)
            pg.merge_transformed_page(sp, tf)
    out = Path(args.output)
    with out.open("wb") as fh:
        w.write(fh)
    return {"tool": "booklet-pdf", "output": str(out), "pages": spreads, "sheets": m // 4, "bytes": out.stat().st_size}


def cmd_scan_enhance(args):
    from PIL import ImageEnhance, ImageOps, ImageFilter
    imgs = _render_pages_pil(args.input, dpi=args.dpi)
    strength = max(0.2, min(1.0, args.strength / 100.0))
    enhanced = []
    for im in imgs:
        if args.preset == "bw":
            g = ImageOps.autocontrast(im.convert("L"), cutoff=int(5 * strength))
            th = int(195 - 35 * (1 - strength))
            g = g.point(lambda v: int(v * 0.25) if v < th else 255)
            enhanced.append(g.convert("RGB"))
        else:
            rgb = ImageOps.autocontrast(im.convert("RGB"), cutoff=int(4 * strength))
            rgb = ImageEnhance.Contrast(rgb).enhance(1.0 + (0.65 if args.preset == "receipt" else 0.35) * strength)
            rgb = ImageEnhance.Brightness(rgb).enhance(1.0 + 0.12 * strength)
            if args.preset != "soft":
                rgb = rgb.filter(ImageFilter.UnsharpMask(radius=1.2, percent=int(120 * strength), threshold=3))
            enhanced.append(rgb)
    out = Path(args.output)
    enhanced[0].save(out, "PDF", resolution=float(args.dpi), save_all=True, append_images=enhanced[1:])
    return {"tool": "scan-enhance-pdf", "output": str(out), "pages": len(enhanced), "preset": args.preset, "bytes": out.stat().st_size}


def cmd_workflow(args):
    import tempfile
    PRESETS = {
        "email-clean": ["compress", "strip-metadata"],
        "gdpr-share": ["flatten", "grayscale", "strip-metadata"],
        "print-handout": ["2up", "page-numbers", "strip-metadata"],
        "scan-archive": ["scan-enhance", "compress", "strip-metadata"],
    }
    steps = [s.strip().lower() for s in args.steps.split(",") if s.strip()] if args.steps else PRESETS[args.preset]
    cur = Path(args.input)
    with tempfile.TemporaryDirectory(prefix="pdfpangea-wf-") as td:
        for i, st in enumerate(steps):
            nxt = Path(td) / f"step-{i}.pdf"
            if st == "flatten":
                cmd_flatten(argparse.Namespace(input=str(cur), output=str(nxt)))
            elif st == "grayscale":
                cmd_raster_export(argparse.Namespace(cmd="grayscale-pdf", input=str(cur), dpi=150, mode="gray", threshold=160, output=str(nxt)))
            elif st == "scan-enhance":
                cmd_scan_enhance(argparse.Namespace(input=str(cur), preset="clean", dpi=180, strength=65, output=str(nxt)))
            elif st == "compress":
                cmd_compress(argparse.Namespace(input=str(cur), mode="lossless", dpi=120, quality=70, output=str(nxt)))
            elif st == "2up":
                cmd_nup(argparse.Namespace(input=str(cur), nup=2, sheet="a4", gap=10, output=str(nxt)))
            elif st == "booklet":
                cmd_booklet(argparse.Namespace(input=str(cur), sheet="a4", binding="ltr", margin=12, output=str(nxt)))
            elif st == "reverse":
                cmd_reverse(argparse.Namespace(inputs=[str(cur)], mode="reverse", reverse_second=True, output=str(nxt)))
            elif st == "rotate-90":
                cmd_rotate(argparse.Namespace(input=str(cur), angle=90, pages="", output=str(nxt)))
            elif st == "page-numbers":
                cmd_page_numbers(argparse.Namespace(input=str(cur), pos="bc", fmt="po", start=1, size=11, output=str(nxt)))
            elif st == "strip-metadata":
                cmd_metadata(argparse.Namespace(input=str(cur), inspect=False, strip=True, title=None, author=None, subject=None, keywords=None, creator=None, output=str(nxt)))
            else:
                raise RuntimeError(f"Unknown workflow step: {st}")
            cur = nxt
        out = Path(args.output)
        out.write_bytes(cur.read_bytes())
    return {"tool": "workflow-pdf", "output": str(out), "steps": steps, "bytes": out.stat().st_size}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pdfpangea.py", description="pdf pangea 100% offline PDF CLI")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    p.add_argument("--check", action="store_true", help="Check dependencies and exit (JSON only, reads/writes no files)")
    p.add_argument("--version", action="version", version=f"pdfpangea {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=False)

    sub.add_parser("list", help="List available offline tools").set_defaults(fn=cmd_list)

    m = sub.add_parser("merge", help="Merge PDFs")
    m.add_argument("inputs", nargs="+")
    m.add_argument("-o", "--output", required=True)
    m.set_defaults(fn=cmd_merge)

    sp = sub.add_parser("split", help="Split PDF into pages or ranges")
    sp.add_argument("input")
    sp.add_argument("--ranges", default="", help="Semicolon-separated ranges, e.g. '1-2;3-5'")
    sp.add_argument("-o", "--output", required=True, help="Output directory")
    sp.set_defaults(fn=cmd_split)

    rm = sub.add_parser("remove-pages", help="Remove pages")
    rm.add_argument("input")
    rm.add_argument("--pages", required=True)
    rm.add_argument("-o", "--output", required=True)
    rm.set_defaults(fn=cmd_remove_pages)

    ex = sub.add_parser("extract-pages", help="Extract pages")
    ex.add_argument("input")
    ex.add_argument("--pages", required=True)
    ex.add_argument("-o", "--output", required=True)
    ex.set_defaults(fn=cmd_extract_pages)

    rot = sub.add_parser("rotate", help="Rotate pages")
    rot.add_argument("input")
    rot.add_argument("--angle", type=int, choices=[90, 180, 270], default=90)
    rot.add_argument("--pages", default="")
    rot.add_argument("-o", "--output", required=True)
    rot.set_defaults(fn=cmd_rotate)

    rev = sub.add_parser("reverse-pdf", help="Reverse or interleave pages")
    rev.add_argument("inputs", nargs="+")
    rev.add_argument("--mode", choices=["reverse", "interleave"], default="reverse")
    rev.add_argument("--no-reverse-second", dest="reverse_second", action="store_false", default=True)
    rev.add_argument("-o", "--output", required=True)
    rev.set_defaults(fn=cmd_reverse)

    cr = sub.add_parser("crop-pdf", help="Crop page margins in points")
    cr.add_argument("input")
    cr.add_argument("--top", type=float, default=0)
    cr.add_argument("--right", type=float, default=0)
    cr.add_argument("--bottom", type=float, default=0)
    cr.add_argument("--left", type=float, default=0)
    cr.add_argument("--pages", default="")
    cr.add_argument("-o", "--output", required=True)
    cr.set_defaults(fn=cmd_crop)

    rs = sub.add_parser("resize-pdf", help="Resize pages to standard format")
    rs.add_argument("input")
    rs.add_argument("--size", choices=list(PAGE_SIZES.keys()), default="a4")
    rs.add_argument("--orient", choices=["auto", "portrait", "landscape"], default="auto")
    rs.add_argument("--margin", type=float, default=0)
    rs.add_argument("-o", "--output", required=True)
    rs.set_defaults(fn=cmd_resize)

    nu = sub.add_parser("nup-pdf", help="Multiple pages per sheet")
    nu.add_argument("input")
    nu.add_argument("--nup", type=int, choices=[2, 4, 6, 9], default=4)
    nu.add_argument("--sheet", choices=["a4", "letter"], default="a4")
    nu.add_argument("--gap", type=float, default=12)
    nu.add_argument("-o", "--output", required=True)
    nu.set_defaults(fn=cmd_nup)

    fl = sub.add_parser("flatten-pdf", help="Flatten forms & annotations")
    fl.add_argument("input")
    fl.add_argument("-o", "--output", required=True)
    fl.set_defaults(fn=cmd_flatten)

    wm = sub.add_parser("watermark", help="Add text watermark")
    wm.add_argument("input")
    wm.add_argument("--text", default="CONFIDENTIAL")
    wm.add_argument("--size", type=int, default=48)
    wm.add_argument("--opacity", type=int, default=25)
    wm.add_argument("--color", default="#b5532f")
    wm.add_argument("--angle", type=int, default=45)
    wm.add_argument("-o", "--output", required=True)
    wm.set_defaults(fn=cmd_watermark)

    pn = sub.add_parser("page-numbers", help="Add page numbers")
    pn.add_argument("input")
    pn.add_argument("--pos", choices=["tl", "tc", "tr", "bl", "bc", "br"], default="bc")
    pn.add_argument("--fmt", choices=["n", "p", "po", "nn"], default="n")
    pn.add_argument("--start", type=int, default=1)
    pn.add_argument("--size", type=int, default=11)
    pn.add_argument("-o", "--output", required=True)
    pn.set_defaults(fn=cmd_page_numbers)

    hf = sub.add_parser("header-footer-pdf", help="Add headers and footers")
    hf.add_argument("input")
    hf.add_argument("--hl", default="")
    hf.add_argument("--hc", default="")
    hf.add_argument("--hr", default="")
    hf.add_argument("--fl", default="")
    hf.add_argument("--fc", default="Page {page} of {total}")
    hf.add_argument("--fr", default="")
    hf.add_argument("--size", type=int, default=10)
    hf.add_argument("--color", default="#3a2a1f")
    hf.add_argument("--margin", type=float, default=24)
    hf.add_argument("--pages", default="")
    hf.add_argument("-o", "--output", required=True)
    hf.set_defaults(fn=cmd_header_footer)

    md = sub.add_parser("pdf-metadata", help="Inspect, edit, or strip metadata")
    md.add_argument("input")
    md.add_argument("--inspect", action="store_true")
    md.add_argument("--strip", action="store_true")
    md.add_argument("--title", default=None)
    md.add_argument("--author", default=None)
    md.add_argument("--subject", default=None)
    md.add_argument("--keywords", default=None)
    md.add_argument("--creator", default=None)
    md.add_argument("--producer", default=None)
    md.add_argument("-o", "--output", default=None)
    md.set_defaults(fn=cmd_metadata)

    pt = sub.add_parser("pdf-to-text", help="Extract text from PDF")
    pt.add_argument("input")
    pt.add_argument("-o", "--output", default=None)
    pt.set_defaults(fn=cmd_pdf_to_text)

    tp = sub.add_parser("text-to-pdf", help="Create PDF from text/Markdown")
    tp.add_argument("input", nargs="?", default=None)
    tp.add_argument("--text", default="")
    tp.add_argument("--font", choices=["Helvetica", "Times-Roman", "Courier"], default="Helvetica")
    tp.add_argument("--size", choices=["a4", "letter"], default="a4")
    tp.add_argument("--fontsize", type=float, default=11)
    tp.add_argument("--margin", type=float, default=48)
    tp.add_argument("-o", "--output", required=True)
    tp.set_defaults(fn=cmd_text_to_pdf)

    for nm in ("jpg-to-pdf", "png-to-pdf", "gif-to-pdf"):
        im = sub.add_parser(nm, help=f"Convert {nm.split('-')[0].upper()} to PDF")
        im.add_argument("inputs", nargs="+")
        if nm == "gif-to-pdf":
            im.add_argument("--step", type=int, default=1)
        im.add_argument("-o", "--output", required=True)
        im.set_defaults(fn=cmd_images_to_pdf)

    ei = sub.add_parser("extract-images", help="Extract embedded images")
    ei.add_argument("input")
    ei.add_argument("-o", "--output", required=True, help="Output directory")
    ei.set_defaults(fn=cmd_extract_images)

    cp = sub.add_parser("compress", help="Lossless stream compression")
    cp.add_argument("input")
    cp.add_argument("-o", "--output", required=True)
    cp.set_defaults(fn=cmd_compress)

    for nm in ("pdf-to-jpg", "pdf-to-png", "pdf-to-gif", "grayscale-pdf"):
        rp = sub.add_parser(nm, help=f"Raster tool: {nm}")
        rp.add_argument("input")
        rp.add_argument("--dpi", type=int, default=150)
        if nm == "pdf-to-jpg":
            rp.add_argument("--quality", type=int, default=85)
        if nm == "pdf-to-gif":
            rp.add_argument("--width", type=int, default=480)
            rp.add_argument("--delay", type=float, default=1.0)
        if nm == "grayscale-pdf":
            rp.add_argument("--mode", choices=["gray", "bw"], default="gray")
            rp.add_argument("--threshold", type=int, default=160)
        rp.add_argument("-o", "--output", required=True)
        rp.set_defaults(fn=cmd_raster_export)

    cmp_p = sub.add_parser("compare-pdf", help="Compare text of two PDFs")
    cmp_p.add_argument("first")
    cmp_p.add_argument("second")
    cmp_p.set_defaults(fn=cmd_compare)

    ul = sub.add_parser("unlock-pdf", help="Unlock a password-protected or restricted PDF locally")
    ul.add_argument("input")
    ul.add_argument("--password", default="")
    ul.add_argument("-o", "--output", required=True)
    ul.set_defaults(fn=cmd_unlock)

    i2p = sub.add_parser("images-to-pdf", help="Convert JPG/PNG/WebP/BMP/GIF images to one PDF")
    i2p.add_argument("inputs", nargs="+")
    i2p.add_argument("--size", choices=["fit", "a4", "letter"], default="a4")
    i2p.add_argument("-o", "--output", required=True)
    i2p.set_defaults(fn=cmd_images_to_pdf)

    bk = sub.add_parser("booklet-pdf", help="Arrange PDF pages as a double-sided folded booklet")
    bk.add_argument("input")
    bk.add_argument("--sheet", choices=["a4", "letter"], default="a4")
    bk.add_argument("--binding", choices=["ltr", "rtl"], default="ltr")
    bk.add_argument("--margin", type=float, default=12)
    bk.add_argument("-o", "--output", required=True)
    bk.set_defaults(fn=cmd_booklet)

    se = sub.add_parser("scan-enhance-pdf", help="Whiten scanned PDF backgrounds and sharpen text")
    se.add_argument("input")
    se.add_argument("--preset", choices=["clean", "bw", "receipt", "soft"], default="clean")
    se.add_argument("--dpi", type=int, default=200)
    se.add_argument("--strength", type=int, default=65)
    se.add_argument("-o", "--output", required=True)
    se.set_defaults(fn=cmd_scan_enhance)

    wf = sub.add_parser("workflow-pdf", help="Chain multiple offline PDF steps in one run")
    wf.add_argument("input")
    wf.add_argument("--preset", choices=["email-clean", "gdpr-share", "print-handout", "scan-archive"], default="email-clean")
    wf.add_argument("--steps", default="", help="Comma-separated steps overriding --preset")
    wf.add_argument("-o", "--output", required=True)
    wf.set_defaults(fn=cmd_workflow)

    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "check", False):
        return cmd_check()
    if not args.cmd:
        parser.error("a command is required (use 'list' or --check)")
    if args.cmd == "list":
        cmd_list(args)
        return 0
    _guard_outputs(args)
    res = args.fn(args)
    if args.json:
        print(json.dumps({"ok": True, "offline": True, **res}, indent=2))
    else:
        print(f"OK ({res.get('tool')}): {json.dumps(res)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
