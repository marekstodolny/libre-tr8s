"""Synthetic-data tests for docbook2md.py (no TRON files needed)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import docbook2md as d  # noqa: E402

MAIN = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE book PUBLIC "-//OASIS//DTD DocBook XML V4.5//EN" "http://example.invalid/docbookx.dtd">
<book id="index"><title>Demo Kernel</title>
  <chapter id="c1"><title>Chapter</title>
    <para>Text with <literal>code</literal>, <emphasis>stress</emphasis> and <xref linkend="x1"/>.</para>
    <note><title>Heads up</title><para>Careful.</para></note>
    <itemizedlist><listitem><para>one</para></listitem><listitem><para>two</para></listitem></itemizedlist>
    <section><title>Funcs</title>
      <xi:include xmlns:xi="http://www.w3.org/2001/XInclude" href="ref_demo.xml" xpointer="xpointer(/section/section)"/>
      <xi:include xmlns:xi="http://www.w3.org/2001/XInclude" href="ref_missing.xml"/>
    </section>
  </chapter>
</book>
"""
REF = """<?xml version="1.0" encoding="utf-8"?>
<reference><title>Reference</title>
  <refentry id="demo_call"><refmeta><refentrytitle>demo_call</refentrytitle></refmeta>
    <refnamediv><refname>demo_call</refname><refpurpose>Does a thing</refpurpose></refnamediv>
    <refsect1><title>C Language Interface</title>
      <funcsynopsis><funcprototype><funcdef>ER ercd = <function>demo_call</function></funcdef>
        <paramdef>ID <parameter>id</parameter></paramdef></funcprototype></funcsynopsis></refsect1>
    <refsect1><title>Parameter</title>
      <informaltable><tgroup cols="2"><tbody>
        <row><entry>ID</entry><entry><varname>id</varname> a | b</entry></row>
      </tbody></tgroup></informaltable></refsect1>
  </refentry></reference>
"""


class ConvertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        for name, text in (("demo_main.xml", MAIN), ("demo.xml", REF)):
            with open(os.path.join(self.tmp.name, name), "w", encoding="utf-8") as f:
                f.write(text)
        self.text, self.warnings = d.convert(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_headings_and_inline(self):
        self.assertIn("# Demo Kernel", self.text)
        self.assertIn("## Chapter", self.text)
        self.assertIn("`code`", self.text)
        self.assertIn("*stress*", self.text)
        self.assertIn("(see x1)", self.text)

    def test_note_and_list(self):
        self.assertIn("> **Heads up**", self.text)
        self.assertIn("- one\n- two", self.text)

    def test_include_maps_ref_prefix(self):
        self.assertIn("demo_call", self.text)
        self.assertIn("**demo_call**: Does a thing", self.text)
        self.assertIn("ER ercd = demo_call(ID id);", self.text)

    def test_missing_include_is_reported_not_fatal(self):
        self.assertIn("missing include ref_missing.xml", self.warnings)

    def test_table_shape_and_pipe_escape(self):
        lines = [ln for ln in self.text.splitlines() if ln.startswith("|")]
        self.assertEqual(lines[0], "|  |  |")
        self.assertEqual(lines[1], "|---|---|")
        self.assertIn("a \\| b", lines[2])


if __name__ == "__main__":
    unittest.main()
