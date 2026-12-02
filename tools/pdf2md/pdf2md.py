"""Convert a PDF to markdown with one '<!-- page N -->' marker per page.

usage: pdf2md.py IN.pdf OUT.md
Needs pymupdf4llm (see pdf2md.sh, which sets up a local venv).

Two-column pages are detected (no body text crosses the page centre) and each column is
converted on its own, because the layout model otherwise merges side-by-side tables.
"""
import re
import sys

import pymupdf
import pymupdf4llm

TOP, BOTTOM = 70, 800  # ignore header/footer bands when looking for a gutter


def column_clips(page):
    """Return [left, right] clip rects if the page looks two-column, else None."""
    r = page.rect
    cx = r.width / 2
    words = [w for w in page.get_text("words") if TOP < w[1] < min(BOTTOM, r.height)]
    left = sum(1 for w in words if w[2] <= cx)
    right = sum(1 for w in words if w[0] >= cx)
    crossing = sum(1 for w in words if w[0] < cx < w[2])
    if crossing == 0 and left >= 20 and right >= 20:
        return [pymupdf.Rect(0, 0, cx, r.height), pymupdf.Rect(cx, 0, r.width, r.height)]
    return None


def tokens(text):
    return set(re.findall(r"[A-Za-z0-9]{3,}", text.replace("<br>", " ")))


def main(src, dst):
    doc = pymupdf.open(src)
    tmp = pymupdf.open()
    origin = []  # (pdf page number, column label) per tmp page
    for i, page in enumerate(doc, 1):
        clips = column_clips(page)
        for label, clip in zip(("left", "right"), clips) if clips else [(None, page.rect)]:
            np = tmp.new_page(width=clip.width, height=clip.height)
            np.show_pdf_page(np.rect, doc, i - 1, clip=clip)
            origin.append((i, label))
    chunks = pymupdf4llm.to_markdown(tmp, page_chunks=True, use_ocr=False)
    got = {}
    for (n, _), c in zip(origin, chunks):
        got.setdefault(n, set()).update(tokens(c["text"]))
    with open(dst, "w", encoding="utf-8") as f:
        last = None
        for (n, label), c in zip(origin, chunks):
            if n != last:
                f.write(f"<!-- page {n} -->\n\n")
                last = n
            if label:
                f.write(f"<!-- {label} column -->\n\n")
            f.write(c["text"].strip() + "\n\n")
    # Verify: words in the PDF text layer that never made it into the markdown page.
    bad = []
    for i, page in enumerate(doc, 1):
        missing = tokens(page.get_text()) - got.get(i, set())
        if len(missing) > 2:
            bad.append((i, sorted(missing)[:6]))
    for i, m in bad:
        print(f"check: page {i}: {len(m)}+ words missing/garbled, e.g. {', '.join(m)} - verify against PDF")
    split = sum(1 for _, l in origin if l == "left")
    print(f"wrote {dst} ({len(doc)} pages, {split} split into columns)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
