#!/usr/bin/env python3
"""docbook2md.py -- convert a DocBook 4.5 book (as a zip or a directory of XML files) to markdown.

Written for the TRON Forum specification packages, where a main book file pulls per-API reference
files in with XInclude (`ref_X.xml`, shipped as `X.xml`). Standard library only.

Usage:
    python3 -I docbook2md.py <book.zip|dir> <out.md> [--main tkernel_main.xml]

It handles the elements those books use (chapters, sections, reference entries, paragraphs, lists,
tables, synopses, notes, figures) and reports anything it had to skip on stderr. Tables become
GitHub tables; figures become a one-line placeholder naming the image file.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

XI = "{http://www.w3.org/2001/XInclude}"
SKIP = {"indexterm", "refentryinfo", "refmeta", "colspec", "spanspec", "revhistory", "copyright",
        "abstract", "titleabbrev", "primary", "secondary", "tertiary", "see", "seealso"}
SECTIONS = {"book", "part", "chapter", "appendix", "section", "reference", "refentry", "refsect1",
            "refsect2", "refsect3", "sect1", "sect2", "sect3", "glossary", "preface", "article"}
NOTES = {"note", "warning", "tip", "caution", "important"}
CODE_INLINE = {"literal", "varname", "function", "parameter", "errorname", "errorcode", "returnvalue",
               "constant", "type", "structname", "structfield", "filename", "command", "option",
               "replaceable", "envar", "code", "token", "symbol", "computeroutput", "userinput"}


class Source:
    """Reads XML files from a zip or a directory, by base name."""

    def __init__(self, path: str):
        self.files: dict[str, bytes] = {}
        if os.path.isdir(path):
            for root, _, names in os.walk(path):
                for n in names:
                    with open(os.path.join(root, n), "rb") as f:
                        self.files[n] = f.read()
        else:
            with zipfile.ZipFile(path) as z:
                for info in z.infolist():
                    if not info.is_dir():
                        self.files[os.path.basename(info.filename)] = z.read(info)

    def xml(self, name: str):
        data = self.files.get(name)
        if data is None:
            return None
        text = data.decode("utf-8", "replace")
        text = re.sub(r"<!DOCTYPE[^>\[]*(\[[^\]]*\])?\s*>", "", text)   # external DTD is not loaded
        for name, ch in (("nbsp", "\u00a0"), ("ne", "\u2260"), ("le", "\u2264"), ("ge", "\u2265"),
                         ("rarr", "\u2192"), ("larr", "\u2190"), ("times", "\u00d7")):
            text = text.replace(f"&{name};", ch)
        return ET.fromstring(text)


class Converter:
    def __init__(self, src: Source):
        self.src = src
        self.warnings: set[str] = set()

    # -- inline -----------------------------------------------------------------------------
    def inline(self, el) -> str:
        """Text of an element with inline markup applied; block children are flattened to spaces."""
        out = [el.text or ""]
        for ch in el:
            out.append(self.inline_child(ch))
            out.append(ch.tail or "")
        return re.sub(r"[ \t\r\n]+", " ", "".join(out))

    def inline_child(self, ch) -> str:
        tag = ch.tag
        if tag in SKIP or tag == f"{XI}include":
            return ""
        inner = self.inline(ch)
        if tag in CODE_INLINE:
            inner = inner.strip()
            return f"`{inner}`" if inner else ""
        if tag in ("emphasis", "firstterm", "citetitle", "foreignphrase"):
            return f"*{inner.strip()}*" if inner.strip() else ""
        if tag == "superscript":
            return f"^{inner}"
        if tag == "subscript":
            return f"~{inner}"
        if tag == "xref":
            return f"(see {ch.get('linkend', '?')})"
        return inner

    # -- blocks -----------------------------------------------------------------------------
    def mixed(self, el, level: int) -> list[str]:
        """Blocks for an element whose children mix text and block elements (para, listitem...)."""
        blocks: list[str] = []
        buf = [el.text or ""]

        def flush():
            text = re.sub(r"[ \t\r\n]+", " ", "".join(buf)).strip()
            if text:
                blocks.append(text)
            buf.clear()

        for ch in el:
            if self.is_block(ch):
                flush()
                blocks.extend(self.block(ch, level))
            else:
                buf.append(self.inline_child(ch))
            buf.append(ch.tail or "")
        flush()
        return blocks

    def is_block(self, ch) -> bool:
        return ch.tag in SECTIONS | NOTES | {
            "para", "simpara", "itemizedlist", "orderedlist", "simplelist", "variablelist",
            "programlisting", "synopsis", "screen", "funcsynopsis", "informaltable", "table",
            "figure", "informalfigure", "mediaobject", "example", "glossentry", "address",
            "refnamediv", "legalnotice", "bookinfo", "qandaset", f"{XI}include"}

    def block(self, el, level: int) -> list[str]:
        tag = el.tag
        if tag in SKIP:
            return []
        if tag == f"{XI}include":
            return self.include(el, level)
        if tag in SECTIONS:
            return self.section(el, level)
        if tag in ("para", "simpara"):
            return self.mixed(el, level)
        if tag in NOTES:
            return self.note(el, level)
        if tag in ("itemizedlist", "orderedlist", "simplelist"):
            return self.lst(el, level)
        if tag == "variablelist":
            return self.varlist(el, level)
        if tag in ("programlisting", "synopsis", "screen"):
            return ["```\n" + "".join(el.itertext()).strip("\n") + "\n```"]
        if tag == "funcsynopsis":
            return self.funcsynopsis(el)
        if tag in ("informaltable", "table"):
            return self.table(el)
        if tag in ("figure", "informalfigure", "mediaobject", "example"):
            return self.figure(el, level)
        if tag == "refnamediv":
            names = ", ".join(self.inline(n).strip() for n in el.findall("refname"))
            purpose = self.inline(el.find("refpurpose")).strip() if el.find("refpurpose") is not None else ""
            return [f"**{names}**" + (f": {purpose}" if purpose else "")]
        if tag == "glossentry":
            term = el.find("glossterm")
            d = el.find("glossdef")
            body = " ".join(self.mixed(d, level)) if d is not None else ""
            return [f"**{self.inline(term).strip() if term is not None else ''}**: {body}"]
        if tag in ("address", "legalnotice", "bookinfo", "qandaset"):
            return self.container(el, level)
        self.warnings.add(f"skipped <{tag}>")
        return []

    def container(self, el, level: int) -> list[str]:
        blocks: list[str] = []
        for ch in el:
            if ch.tag == "title":
                blocks.append(f"**{self.inline(ch).strip()}**")
            elif ch.tag == "pubdate":
                blocks.append(f"*{self.inline(ch).strip()}*")
            elif self.is_block(ch):
                blocks.extend(self.block(ch, level))
        return blocks

    def title_of(self, el) -> str:
        t = el.find("title")
        if t is not None:
            return self.inline(t).strip()
        if el.tag == "refentry":
            rt = el.find("refmeta/refentrytitle")
            if rt is not None:
                return self.inline(rt).strip()
        return ""

    def section(self, el, level: int) -> list[str]:
        blocks: list[str] = []
        title = self.title_of(el)
        if title:
            blocks.append("#" * min(max(level, 1), 6) + " " + title)
        for ch in el:
            if ch.tag == "title":
                continue
            if ch.tag == "bookinfo":
                blocks.extend(self.container(ch, level + 1))
            elif self.is_block(ch):
                blocks.extend(self.block(ch, level + 1))
        return blocks

    def include(self, el, level: int) -> list[str]:
        href = el.get("href", "")
        root = self.src.xml(href)
        if root is None:
            root = self.src.xml(re.sub(r"^ref_", "", href))
        if root is None:
            self.warnings.add(f"missing include {href}")
            return []
        blocks: list[str] = []
        children = list(root) if root.tag in ("reference", "section") else [root]
        for ch in children:
            if ch.tag == "title" and root.tag == "reference":
                continue
            if self.is_block(ch):
                blocks.extend(self.block(ch, level))
        return blocks

    def note(self, el, level: int) -> list[str]:
        lines: list[str] = []
        for b in self.container(el, level) if el.find("title") is not None else self.mixed(el, level):
            lines.extend(("> " + ln) if ln else ">" for ln in b.split("\n"))
            lines.append(">")
        return ["\n".join(lines).rstrip(">\n ").rstrip()] if lines else []

    def lst(self, el, level: int) -> list[str]:
        ordered = el.tag == "orderedlist"
        lines = []
        items = el.findall("listitem") if el.tag != "simplelist" else el.findall("member")
        for i, item in enumerate(items, 1):
            parts = self.mixed(item, level) if item.tag == "listitem" else [self.inline(item).strip()]
            first = parts[0] if parts else ""
            lines.append(f"{i}. {first}" if ordered else f"- {first}")
            for extra in parts[1:]:
                lines.extend("   " + ln for ln in extra.split("\n"))
        return ["\n".join(lines)] if lines else []

    def varlist(self, el, level: int) -> list[str]:
        lines = []
        for ent in el.findall("varlistentry"):
            terms = ", ".join(self.inline(t).strip() for t in ent.findall("term"))
            li = ent.find("listitem")
            body = " ".join(self.mixed(li, level)) if li is not None else ""
            lines.append(f"- **{terms}**: {body}")
        return ["\n".join(lines)] if lines else []

    def funcsynopsis(self, el) -> list[str]:
        out = []
        for info in el.findall("funcsynopsisinfo"):
            out.append("".join(info.itertext()).strip())
        for proto in el.findall("funcprototype"):
            fd = proto.find("funcdef")
            ret = re.sub(r"\s+", " ", "".join(fd.itertext())).strip() if fd is not None else ""
            params = [re.sub(r"\s+", " ", "".join(p.itertext())).strip() for p in proto.findall("paramdef")]
            if proto.find("void") is not None and not params:
                params = ["void"]
            out.append(f"{ret}({', '.join(params)});")
        return ["```c\n" + "\n".join(out) + "\n```"] if out else []

    def table(self, el) -> list[str]:
        title = el.find("title")
        blocks = [f"**{self.inline(title).strip()}**"] if title is not None else []
        for tg in el.findall("tgroup"):
            rows = []
            head = tg.find("thead")
            header = None
            if head is not None:
                hr = head.findall("row")
                if hr:
                    header = [self.cell(e) for e in hr[0].findall("entry")]
                    rows.extend([self.cell_row(r) for r in hr[1:]])
            body = tg.find("tbody")
            if body is not None:
                rows.extend(self.cell_row(r) for r in body.findall("row"))
            ncols = max([len(header or [])] + [len(r) for r in rows] + [1])
            header = (header or []) + [""] * (ncols - len(header or []))
            lines = ["| " + " | ".join(header) + " |", "|" + "---|" * ncols]
            for r in rows:
                lines.append("| " + " | ".join(r + [""] * (ncols - len(r))) + " |")
            blocks.append("\n".join(lines))
        return blocks

    def cell_row(self, row) -> list[str]:
        return [self.cell(e) for e in row.findall("entry")]

    def cell(self, entry) -> str:
        parts = self.mixed(entry, 1)
        return " <br> ".join(parts).replace("|", "\\|").replace("\n", " ")

    def figure(self, el, level: int) -> list[str]:
        blocks = []
        title = el.find("title")
        if title is not None:
            blocks.append(f"**{self.inline(title).strip()}**")
        imgs = [i.get("fileref", "") for i in el.iter("imagedata")]
        if imgs:
            blocks.append("[figure: " + ", ".join(os.path.basename(i) for i in imgs) + "]")
        for ch in el:
            if ch.tag in ("programlisting", "screen", "para", "simpara", "table", "informaltable"):
                blocks.extend(self.block(ch, level))
        return blocks


def convert(source_path: str, main: str | None = None) -> tuple[str, set[str]]:
    src = Source(source_path)
    if main is None:
        mains = [n for n in src.files if n.endswith("_main.xml")] or \
                [n for n in src.files if n.endswith(".xml")][:1]
        if not mains:
            raise SystemExit("no XML files found")
        main = mains[0]
    root = src.xml(main)
    if root is None:
        raise SystemExit(f"main file not found: {main}")
    conv = Converter(src)
    blocks = conv.block(root, 1)
    return "\n\n".join(b for b in blocks if b.strip()) + "\n", conv.warnings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("source")
    ap.add_argument("out")
    ap.add_argument("--main")
    args = ap.parse_args()
    text, warnings = convert(args.source, args.main)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    for w in sorted(warnings):
        print(f"note: {w}", file=sys.stderr)
    print(f"wrote {args.out} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
