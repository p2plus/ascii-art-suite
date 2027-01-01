import unittest
from pathlib import Path

import asciiart
from asciiart.figlet import (
    SM_KERN,
    SM_SMUSH,
    FigFont,
    FontError,
    list_fonts,
    load_font,
)

BUNDLED_DIR = Path(asciiart.__file__).with_name("fonts")
# loaded from the directory itself: an installed pyfiglet may shadow the
# same names, the bundled files are still what these tests are about
BUNDLED = [FigFont(path) for path in sorted(BUNDLED_DIR.glob("*.flf"))]


def line_width(font, text):
    return max(len(row) for row in font.render(text, width=1000).splitlines())


def greedy_pieces(font, word, width):
    """Text pieces *word* must be broken into when filling lines of *width*."""
    pieces, rest = [], word
    while rest:
        take = 1
        while take < len(rest) and line_width(font, rest[: take + 1]) <= width:
            take += 1
        pieces.append(rest[:take])
        rest = rest[take:]
    return pieces


class TestHeaderParsing(unittest.TestCase):
    def setUp(self):
        self.font = load_font("standard")

    def test_header_fields(self):
        self.assertEqual(self.font.height, 6)
        self.assertEqual(self.font.baseline, 5)
        self.assertEqual(self.font.hardblank, "$")

    def test_smushmode_from_full_layout(self):
        # Standard.flf: full layout 24463 -> horizontal bits 143
        # (smushing with rules 1-4)
        self.assertEqual(self.font.smushmode, 143)

    def test_glyph_inventory(self):
        for code in range(32, 127):
            self.assertIn(code, self.font.glyphs)
        for code in (196, 214, 220, 228, 246, 223):
            self.assertIn(code, self.font.glyphs)

    def test_malformed_header(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.flf"
            bad.write_text("not a font\n")
            with self.assertRaises(FontError):
                FigFont(bad)

    def test_optional_header_fields_are_independent(self):
        # acrobatic.flf & co. carry a print direction but no full layout;
        # figlet.c takes the optional header fields one by one
        import tempfile
        from pathlib import Path

        standard = load_font("standard")
        raw = standard.path.read_text().split("\n")
        required = raw[0].split()[:5]  # flf2a$ height baseline maxlen old_layout
        comments = str(len(standard.comments))
        body = "\n".join(raw[1:])  # comment lines included, the header skips them
        cases = {
            " ".join(required + [comments]): (0, 143),                 # neither
            " ".join(required + [comments, "0"]): (0, 143),            # direction only
            " ".join(required + [comments, "1"]): (1, 143),
            " ".join(required[:4] + ["0", comments]): (0, SM_KERN),
            " ".join(required[:4] + ["-1", comments]): (0, 0),
            " ".join(required + [comments, "0", "24463"]): (0, 143),   # no codetag count
            " ".join(required + [comments, "0", "64", "229"]): (0, SM_KERN),
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "variant.flf"
            for header, (direction, smushmode) in cases.items():
                path.write_text(header + "\n" + body)
                font = FigFont(path)
                self.assertEqual(font.height, 6, header)
                self.assertEqual(font.print_direction, direction, header)
                self.assertEqual(font.smushmode, smushmode, header)
                self.assertEqual(font.glyphs[65], standard.glyphs[65], header)

    def test_header_lines_in_fonts_listing(self):
        # fonts whose header shape the parser did not know showed " 0 rows"
        for ref in list_fonts().values():
            self.assertGreater(ref.height, 0, ref.name)


class TestRendering(unittest.TestCase):
    def test_known_output(self):
        # Lines are right-trimmed; blank trailing glyph rows are dropped.
        out = load_font("standard").render("Hello")
        self.assertEqual(
            out,
            "\n".join([
                " _   _      _ _",
                "| | | | ___| | | ___",
                "| |_| |/ _ \\ | |/ _ \\",
                "|  _  |  __/ | | (_) |",
                "|_| |_|\\___|_|_|\\___/",
            ]),
        )

    def test_line_count_within_height(self):
        for name in ("standard", "mini", "slant", "doom"):
            font = load_font(name)
            out = font.render("Xy")
            self.assertGreaterEqual(len(out.splitlines()), 1, name)
            self.assertLessEqual(len(out.splitlines()), font.height, name)

    def test_hardblank_never_leaks(self):
        for name in ("standard", "shadow", "epic", "graffiti"):
            font = load_font(name)
            out = font.render("Hard Blank Test")
            self.assertNotIn(font.hardblank, out)

    def test_layout_order_full_kern_smush(self):
        font = load_font("standard")
        full = font.render("HHHH", width=400, smushmode=0)
        kern = font.render("HHHH", width=400, smushmode=SM_KERN)
        smush = font.render("HHHH", width=400, smushmode=SM_KERN | SM_SMUSH | 15)
        widths = [len(lines.splitlines()[0]) for lines in (full, kern, smush)]
        self.assertGreaterEqual(widths[0], widths[1])
        self.assertGreaterEqual(widths[1], widths[2])
        self.assertGreater(widths[0], widths[2])

    def test_word_wrap_keeps_width_and_wraps(self):
        font = load_font("standard")
        out = font.render("alpha bravo charlie delta echo foxtrot", width=30)
        self.assertLessEqual(max(len(line) for line in out.splitlines()), 30)
        # wrapped into multiple figures separated by one blank line
        figures = out.split("\n\n")
        self.assertGreaterEqual(len(figures), 2)

    def test_word_wrap_does_not_repeat_lines(self):
        # regression: every wrapped line used to come out twice, the second
        # time with a word cut off mid-glyph
        font = load_font("standard")
        text = "alpha bravo charlie delta"
        self.assertEqual(
            font.render(text, width=40).split("\n\n"),
            [font.render(word) for word in text.split()],
        )
        self.assertEqual(
            font.render(text, width=60).split("\n\n"),
            [font.render("alpha bravo"), font.render("charlie delta")],
        )

    def test_break_in_overlong_word_then_more_words(self):
        font = load_font("standard")
        # "charlie" is 32 columns, so at 30 it breaks before the e; the tail
        # piece still shares its line with the word that follows
        self.assertEqual(greedy_pieces(font, "charlie", 30), ["charli", "e"])
        out = font.render("alpha bravo charlie delta", width=30)
        self.assertEqual(
            out.split("\n\n"),
            [font.render("alpha"), font.render("bravo"),
             font.render("charli"), font.render("e delta")],
        )
        out = font.render("aaaaaaaa b", width=12)
        figures = out.split("\n\n")
        self.assertEqual(figures[-1], font.render("b"))
        self.assertEqual(
            figures[:-1],
            [font.render(piece) for piece in greedy_pieces(font, "aaaaaaaa", 12)],
        )

    def test_word_wrap_moves_whole_words(self):
        font = load_font("standard")
        out = font.render("ab cd", width=line_width(font, "ab cd") - 1)
        self.assertEqual(out.split("\n\n"), [font.render("ab"), font.render("cd")])

    def test_wrapped_lines_start_at_column_zero(self):
        # the space at the wrap point is consumed, not carried over as a
        # blank glyph in front of the next word
        font = load_font("standard")
        out = font.render("hello world foo", width=line_width(font, "hello world"))
        self.assertEqual(out.split("\n\n")[-1], font.render("foo"))

    def test_space_that_does_not_fit_wraps_without_leading_blank(self):
        font = load_font("standard")
        out = font.render("a b c", width=line_width(font, "a b"))
        self.assertEqual(out.split("\n\n"), [font.render("a b"), font.render("c")])

    def test_glyph_wider_than_width_is_still_rendered(self):
        # figlet prints a glyph that exceeds the width instead of dropping it
        font = load_font("standard")
        out = font.render("hi", width=3)
        self.assertEqual(out.split("\n\n"), [font.render("h"), font.render("i")])

    def test_word_longer_than_width_breaks_at_glyphs(self):
        font = load_font("standard")
        for word in ("abcdefgh", "aaaaaaaa"):
            for width in (12, 20):
                out = font.render(word, width=width)
                pieces = greedy_pieces(font, word, width)
                self.assertEqual(
                    out.split("\n\n"),
                    [font.render(piece) for piece in pieces], width,
                )

    def test_consecutive_spaces_add_constant_width(self):
        font = load_font("standard")
        widths = [line_width(font, "a" + " " * n + "b") for n in range(1, 5)]
        steps = {b - a for a, b in zip(widths, widths[1:])}
        self.assertEqual(len(steps), 1, widths)
        self.assertGreater(steps.pop(), 0)

    def test_width_below_one_is_rejected(self):
        with self.assertRaises(ValueError):
            load_font("standard").render("x", width=0)

    def test_spaces_left_at_a_wrap_point_are_dropped(self):
        # consecutive spaces used to carry over as blank glyphs in front of
        # the next line's first word
        font = load_font("standard")
        out = font.render("ab   cd", width=12)
        self.assertEqual(out.split("\n\n"), [font.render("a"), font.render("b"),
                                             font.render("cd")])
        for other in ("mini", "slant", "doom", "big"):
            font = load_font(other)
            out = font.render("hello   world  foo", width=30)
            figures = [f.strip() for f in out.split("\n\n")]
            groups = ["hello", "world", "foo", "world  foo", "hello   world"]
            words = [font.render(g).strip() for g in groups]
            for figure in figures:
                self.assertIn(figure, words, other)

    def test_line_of_only_spaces_adds_no_blank_line(self):
        # the space glyph of Standard is a hardblank, which used to slip
        # past the blank-line check and emit an extra empty line
        font = load_font("standard")
        self.assertEqual(font.render("ab\n   \ncd"), font.render("ab\ncd"))

    def test_explicit_newline(self):
        out = load_font("mini").render("ab\ncd", width=80)
        figures = out.split("\n\n")
        self.assertEqual(len(figures), 2)
        self.assertTrue(all(figure.strip() for figure in figures))

    def test_justify(self):
        font = load_font("mini")
        widths = []
        for justify in ("left", "center", "right"):
            out = font.render("hi", width=60, justify=justify)
            widths.append(max(len(line) for line in out.splitlines()))
        self.assertLess(widths[0], widths[1])
        self.assertLess(widths[1], widths[2])

    def test_unmapped_characters_are_dropped(self):
        out = load_font("standard").render("\x01")
        self.assertEqual(out, "")

    def test_rtl_renders(self):
        out = load_font("standard").render("abc", direction="rtl", width=120)
        self.assertTrue(out)

    def test_rtl_defaults_to_right_justification(self):
        # figlet's default: left for LTR, right for RTL fonts
        font = load_font("standard")
        for direction, justify in (("ltr", "left"), ("rtl", "right")):
            auto = font.render("hi", width=60, direction=direction)
            self.assertEqual(auto, font.render("hi", width=60, direction=direction,
                                               justify=justify), direction)
        self.assertTrue(
            font.render("hi", width=60, direction="rtl").splitlines()[0].startswith(" ")
        )

    def test_invalid_justify(self):
        with self.assertRaises(ValueError):
            load_font("standard").render("x", justify="diagonal")


class TestAllBundledFonts(unittest.TestCase):
    def test_every_font_renders_sample_text(self):
        failures = []
        for font in BUNDLED:
            name = font.name
            try:
                out = font.render("Ascii 0123 Umlaut", width=70)
                self.assertTrue(out)
                self.assertLessEqual(
                    max(len(line) for line in out.splitlines()), 70, name
                )
                self.assertNotIn(font.hardblank, out, name)
            except Exception as exc:  # noqa: BLE001 - collect all failures
                failures.append(f"{name}: {exc!r}")
        self.assertEqual(failures, [])

    def test_every_font_wraps_words_whole(self):
        failures = []
        words = ["one", "two", "three", "four", "five"]
        for font in BUNDLED:
            name = font.name
            widest = max(line_width(font, word) for word in words)
            for width in (widest * 2, widest * 3, widest * 5):
                try:
                    out = font.render(" ".join(words), width=width)
                    figures = out.split("\n\n")
                    # every line is a run of whole words, in order, and no
                    # line repeats the previous one
                    covered = 0
                    for figure in figures:
                        self.assertLessEqual(
                            max(len(line) for line in figure.splitlines()), width,
                            f"{name} at {width}",
                        )
                        matches = [
                            count for count in range(1, len(words) - covered + 1)
                            if figure == font.render(
                                " ".join(words[covered:covered + count]), width=1000
                            )
                        ]
                        if not matches:
                            failures.append(f"{name} at {width}: stray figure {figure!r}")
                            break
                        covered += max(matches)
                    else:
                        if covered != len(words):
                            failures.append(f"{name} at {width}: words lost ({covered})")
                except Exception as exc:  # noqa: BLE001 - collect all failures
                    failures.append(f"{name}: {exc!r}")
        self.assertEqual(failures, [])


class TestDiscovery(unittest.TestCase):
    def test_bundled_fonts_present(self):
        names = set(list_fonts())
        for expected in ("standard", "slant", "big", "mini", "doom", "starwars"):
            self.assertIn(expected, names)

    def test_bundled_source_label(self):
        refs = list_fonts()
        bundled = [ref for ref in refs.values() if ref.path.parent == BUNDLED_DIR]
        for ref in bundled:
            self.assertEqual(ref.source, "bundled", ref.name)
        # without another installation the bundled pack is all there is
        if not any(ref.source in ("pyfiglet", "figlet", "system") for ref in refs.values()):
            self.assertEqual(refs["standard"].source, "bundled")
            self.assertEqual(len(bundled), len(BUNDLED))

    def test_case_insensitive_lookup(self):
        self.assertEqual(load_font("STANDARD").name.lower(), "standard")
        self.assertEqual(load_font("Standard").path, load_font("standard").path)

    def test_unknown_font_suggests_alternatives(self):
        with self.assertRaises(FontError) as ctx:
            load_font("standrd")
        self.assertIn("standard", str(ctx.exception))

    def test_load_by_path(self):
        path = list_fonts()["mini"].path
        font = load_font(str(path))
        self.assertEqual(font.name.lower(), "mini")
        self.assertEqual(font.path, path)

    def test_paths_differing_in_case_are_separate_cache_entries(self):
        import shutil
        import tempfile
        from pathlib import Path

        fonts = list_fonts()
        with tempfile.TemporaryDirectory() as tmp:
            lower, upper = Path(tmp) / "aa.flf", Path(tmp) / "AA.flf"
            shutil.copyfile(fonts["mini"].path, lower)
            shutil.copyfile(fonts["big"].path, upper)
            if lower.read_bytes() == upper.read_bytes():
                self.skipTest("case-insensitive filesystem")
            # the cache used to be keyed on the lowercased path, so the
            # second load returned the first font
            self.assertEqual(load_font(str(lower)).height, 3)
            self.assertEqual(load_font(str(upper)).height, 8)


if __name__ == "__main__":
    unittest.main()
