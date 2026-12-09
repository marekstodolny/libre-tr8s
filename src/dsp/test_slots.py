# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
import unittest

from slots import SlotArray, SlotError, imm_bits_from_raw


class SlotTests(unittest.TestCase):
    def test_reference_words_and_transfer_y(self):
        sa = SlotArray(2, 2)
        sa.claim_reference(0, 0x0400)
        sa.claim_reference(1, 0x0401)
        self.assertEqual(sa.words(), [0x0400, 0x0401])
        self.assertEqual(sa.transfer_y(0), 0)
        self.assertEqual(sa.transfer_y(1), 2)

    def test_reference_conflict_and_range(self):
        sa = SlotArray(1, 1)
        sa.claim_reference(0, 0x0219)
        sa.claim_reference(0, 0x0219)
        with self.assertRaises(SlotError):
            sa.claim_reference(0, 0x021A)
        with self.assertRaises(SlotError):
            SlotArray(2, 2).claim_reference(2, 1)

    def test_take_n(self):
        sa = SlotArray(0, 3)
        sa.take_n([0x1111, 0x2222])
        self.assertEqual(sa.words(), [0x1111, 0x2222, 0])

    def test_imm16_at_byte0(self):
        sa = SlotArray(0, 1)
        sa.overlay_immediate(imm_bits_from_raw(0x28000000, 16), 16, at_bit=0)
        self.assertEqual(sa.words(), [0x2800])

    def test_imm32_spans_two_words(self):
        sa = SlotArray(0, 2)
        sa.overlay_immediate(imm_bits_from_raw(0x28000000, 32), 32, at_bit=0)
        self.assertEqual(sa.words(), [0x2800, 0x0000])

    def test_two_imm16_same_byte_must_agree(self):
        sa = SlotArray(0, 2)
        sa.overlay_immediate(imm_bits_from_raw(0x28000000, 16), 16, at_bit=0)
        sa.overlay_immediate(imm_bits_from_raw(0x28000000, 16), 16, at_bit=0)
        sa.claim_fixed(1, 0x4200)
        self.assertEqual(sa.words(), [0x2800, 0x4200])

    def test_imm_disagreement_raises(self):
        sa = SlotArray(0, 1)
        sa.claim_reference(0, 0x0400)
        with self.assertRaises(SlotError):
            sa.overlay_immediate(imm_bits_from_raw(0x30000000, 16), 16, at_bit=0)

    def test_sequential_skips_reference_on_word_boundary(self):
        sa = SlotArray(0, 2)
        sa.claim_reference(0, 0x0638)
        nxt = sa.overlay_immediate(imm_bits_from_raw(0x30000000, 16), 16, at_bit=None)
        self.assertEqual(sa.words()[0], 0x0638)
        self.assertEqual(sa.words()[1], 0x3000)
        self.assertEqual(nxt, 32)

    def test_sequential_skips_adjacent_references(self):
        sa = SlotArray(0, 3)
        sa.claim_reference(0, 0x0400)
        sa.claim_reference(1, 0x0401)
        nxt = sa.overlay_immediate(0x3000, 16)
        self.assertEqual(sa.words(), [0x0400, 0x0401, 0x3000])
        self.assertEqual(nxt, 48)

    def test_imm24(self):
        sa = SlotArray(0, 2)
        sa.overlay_immediate(imm_bits_from_raw(0x12345600, 24), 24, at_bit=0)
        self.assertEqual(sa.words(), [0x1234, 0x5600])

    def test_two_sequential_reads_advance(self):
        sa = SlotArray(0, 2)
        self.assertEqual(sa.overlay_immediate(0x1111, 16), 16)
        self.assertEqual(sa.overlay_immediate(0x2222, 16), 32)
        self.assertEqual(sa.words(), [0x1111, 0x2222])

    def test_overrun_raises(self):
        sa = SlotArray(0, 1)
        with self.assertRaises(SlotError):
            sa.overlay_immediate(0xFFFFFF, 24, at_bit=0)
        with self.assertRaises(SlotError):
            sa.overlay_immediate(1, 16, at_bit=16)

    def test_imm_vs_imm_disagree(self):
        sa = SlotArray(0, 1)
        sa.overlay_immediate(0x2800, 16, at_bit=0)
        with self.assertRaises(SlotError):
            sa.overlay_immediate(0x3000, 16, at_bit=0)

    def test_imm_then_conflicting_claim(self):
        sa = SlotArray(0, 1)
        sa.overlay_immediate(0x2800, 16, at_bit=0)
        with self.assertRaises(SlotError):
            sa.claim_fixed(0, 0x4200)
        with self.assertRaises(SlotError):
            sa.claim_reference(0, 0x4200)
        sa.claim_fixed(0, 0x2800)

    def test_imm_on_n_owner(self):
        sa = SlotArray(0, 1)
        sa.take_n([0x2800])
        sa.overlay_immediate(0x2800, 16, at_bit=0)
        with self.assertRaises(SlotError):
            sa.overlay_immediate(0x3000, 16, at_bit=0)

    def test_kind_mismatch_raises(self):
        sa = SlotArray(0, 1)
        sa.claim_reference(0, 0x0400)
        with self.assertRaises(SlotError):
            sa.claim_fixed(0, 0x0400)

    def test_input_validation(self):
        sa = SlotArray(0, 2)
        for args in ((0, 0), (0, -1), (0x10000, 16), (-1, 16)):
            with self.assertRaises(SlotError):
                sa.overlay_immediate(*args, at_bit=0)
        with self.assertRaises(SlotError):
            imm_bits_from_raw(0, 0)


if __name__ == "__main__":
    unittest.main()
