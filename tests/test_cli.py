import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from asciiart import __version__, cli
from asciiart.figlet import load_font

try:
    import PIL  # noqa: F401
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class TestTextCommand(unittest.TestCase):
    def test_basic_render(self):
        code, out, err = run_cli("text", "Hi", "-f", "mini", "-w", "40")
        self.assertEqual(code, 0, err)
        self.assertIn("_", out)
        self.assertNotIn("$", out)

    def test_random_font_is_deterministic_with_seed(self):
        first = run_cli("text", "ok", "--random", "--seed", "3")
        second = run_cli("text", "ok", "--random", "--seed", "3")
        self.assertEqual(first[1], second[1])

    def test_unknown_font_fails_cleanly(self):
        code, out, err = run_cli("text", "Hi", "-f", "definitely-not-a-font")
        self.assertEqual(code, 1)
        self.assertIn("asciiart: error:", err)
        self.assertIn("standard", err)  # suggestion included

    def test_stdin_input(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out):
            with mock.patch.object(sys, "stdin", io.StringIO("piped\n")):
                code = cli.main(["text", "-", "-f", "mini", "-w", "40"])
        self.assertEqual(code, 0)
        self.assertIn("_", out.getvalue())

    def test_out_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "banner.txt"
            code, out, err = run_cli("text", "ok", "-f", "mini", "-o", str(path))
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
            self.assertTrue(path.read_text().strip())

    def test_version(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                cli.main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn(__version__, out.getvalue())

    def test_width_below_one_is_an_error(self):
        # used to render nothing at all, exit 0
        for width in ("0", "-5"):
            code, out, err = run_cli("text", "hi", "-w", width)
            self.assertEqual(code, 1, width)
            self.assertIn("width must be at least 1 column", err)


class TestFontsCommand(unittest.TestCase):
    def test_lists_fonts_with_source(self):
        code, out, err = run_cli("fonts")
        self.assertEqual(code, 0, err)
        # whichever installation wins, every row names a known source
        self.assertRegex(out, r"(?im)^standard\s+\d+ rows\s+(bundled|pyfiglet|figlet|system|user|env)\s*$")
        self.assertNotRegex(out, r"(?m)^\S+\s+0 rows")

    def test_verbose_shows_paths(self):
        code, out, err = run_cli("fonts", "-v")
        self.assertEqual(code, 0, err)
        self.assertIn("fonts/", out)


@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class TestImageCommand(unittest.TestCase):
    def setUp(self):
        import io as _io

        from PIL import Image

        buffer = _io.BytesIO()
        gradient = Image.new("L", (60, 30))
        gradient.putdata([int(255 * x / 59) for _ in range(30) for x in range(60)])
        gradient.convert("RGB").save(buffer, "PNG")
        self.png_bytes = buffer.getvalue()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "grad.png"
        self.path.write_bytes(self.png_bytes)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ascii_output(self):
        code, out, err = run_cli("image", str(self.path), "-w", "40")
        self.assertEqual(code, 0, err)
        lines = out.strip("\n").splitlines()
        self.assertEqual(len(lines), 10)  # 40 cols * (30/60) * 0.5 aspect
        self.assertGreaterEqual(len(lines[0]), 20)

    def test_braille_output(self):
        code, out, err = run_cli("image", str(self.path), "-w", "20", "--format", "braille")
        self.assertEqual(code, 0, err)
        self.assertTrue(all(ord(ch) >= 0x2800 for ch in out if ch not in "\n"))
        # -w counts terminal columns, and every braille cell is one column
        lines = out.strip("\n").splitlines()
        self.assertTrue(all(len(line) == 20 for line in lines))

    def test_blocks_color_suppressed_when_piped(self):
        code, out, err = run_cli(
            "image", str(self.path), "-w", "20", "--format", "blocks"
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("\x1b[", out)  # auto color -> none when not a tty

    def test_blocks_color_forced(self):
        code, out, err = run_cli(
            "image", str(self.path), "-w", "20", "--format", "blocks",
            "--color", "24bit",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("\x1b[38;2;", out)

    def test_blocks_color_survives_tone_correction(self):
        # regression: tone correction must not collapse RGB to grayscale
        import io as _io

        from PIL import Image

        hue = Image.new("RGB", (20, 10))
        hue.putdata([(200, 40, 30) for _ in range(20) for _ in range(10)])
        buffer = _io.BytesIO()
        hue.save(buffer, "PNG")
        colored = Path(self.tmp.name) / "hue.png"
        colored.write_bytes(buffer.getvalue())
        code, out, err = run_cli(
            "image", str(colored), "-w", "10", "--format", "blocks",
            "--color", "24bit", "--gamma", "1.5",
        )
        self.assertEqual(code, 0, err)
        codes = re.findall(r"\x1b\[38;2;(\d+);(\d+);(\d+)m", out)
        self.assertTrue(codes)
        self.assertTrue(
            any(not (r == g == b) for r, g, b in codes),
            "colored input must produce non-gray output",
        )

    def test_no_color_env_wins(self):
        env = dict(os.environ, NO_COLOR="1")
        with mock.patch.dict(os.environ, env, clear=True):
            code, out, err = run_cli(
                "image", str(self.path), "-w", "20", "--format", "blocks",
                "--color", "24bit",
            )
        self.assertEqual(code, 0, err)
        self.assertNotIn("\x1b[", out)

    def test_stdin_bytes(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out):
            with mock.patch.object(sys, "stdin",
                                   mock.Mock(buffer=io.BytesIO(self.png_bytes))):
                code = cli.main(["image", "-", "-w", "10"])
        self.assertEqual(code, 0)
        self.assertTrue(out.getvalue().strip())

    def test_missing_file(self):
        code, out, err = run_cli("image", "/nonexistent/img.png")
        self.assertEqual(code, 1)
        self.assertIn("asciiart: error:", err)

    def test_bad_charset(self):
        code, out, err = run_cli("image", str(self.path), "--charset", "   ")
        self.assertEqual(code, 1)
        self.assertIn("asciiart: error:", err)

    def test_charset_name_is_case_insensitive(self):
        lower = run_cli("image", str(self.path), "-w", "20", "--charset", "standard")
        upper = run_cli("image", str(self.path), "-w", "20", "--charset", "STANDARD")
        self.assertEqual(lower[1], upper[1])

    def test_bad_background_rejected_on_opaque_image(self):
        # the background only matters for transparent images, but a bad
        # value is a mistake either way and used to pass silently
        for color in ("#zzzzzz", "#-12345", "#12345", "blue"):
            code, out, err = run_cli("image", str(self.path), "-w", "10", "--bg", color)
            self.assertEqual(code, 1, color)
            self.assertIn("invalid color", err)
            self.assertNotIn("Traceback", err)

    def test_decompression_bomb_is_a_clean_error(self):
        from PIL import Image

        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 100):
            code, out, err = run_cli("image", str(self.path), "-w", "10")
        self.assertEqual(code, 1)
        self.assertIn("asciiart: error:", err)
        self.assertIn("pixels", err)
        self.assertNotIn("Traceback", err)

    def test_stdin_without_binary_buffer_is_a_clean_error(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", io.StringIO("not an image")):
            code = cli.main(["image", "-", "-w", "10"])
        self.assertEqual(code, 1)
        self.assertIn("asciiart: error:", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class TestOptionValidation(unittest.TestCase):
    """Bad option values must exit with a message, never a traceback."""

    IMG = "examples/valley.png"

    def assert_clean_failure(self, *argv, expect: str):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as exc:  # argparse usage errors
                code = exc.code
        self.assertNotEqual(code, 0, argv)
        self.assertNotIn("Traceback", err.getvalue())
        self.assertIn(expect, err.getvalue())
        return code, err.getvalue()

    def test_width_below_one(self):
        for width in ("0", "-5"):
            code, err = self.assert_clean_failure(
                "image", self.IMG, "-w", width, expect="width must be at least 1 column"
            )
            self.assertEqual(code, 1)

    def test_non_finite_numbers_are_rejected_by_the_parser(self):
        for option in ("--aspect", "--brightness", "--contrast", "--gamma", "--threshold"):
            for value in ("inf", "-inf", "nan", "Infinity"):
                code, err = self.assert_clean_failure(
                    "image", self.IMG, "-w", "10", f"{option}={value}", expect="finite"
                )
                self.assertEqual(code, 2, (option, value))  # argparse usage error

    def test_garbage_numbers_are_rejected_by_the_parser(self):
        for option in ("--aspect", "--gamma", "--threshold"):
            self.assert_clean_failure(
                "image", self.IMG, "-w", "10", option, "lots", expect="invalid number"
            )

    def test_gamma_and_aspect_must_be_positive(self):
        for option in ("--gamma", "--aspect"):
            for value in ("0", "-1"):
                self.assert_clean_failure(
                    "image", self.IMG, "-w", "10", option, value,
                    expect=f"argument {option}: must be greater than 0",
                )

    def test_huge_finite_numbers_do_not_overflow(self):
        for option in ("--brightness", "--contrast"):
            code, out, err = run_cli("image", self.IMG, "-w", "10", f"{option}=1e308")
            self.assertEqual(code, 0, err)


@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class TestOutputTarget(unittest.TestCase):
    """Color and -o: a file is not a terminal."""

    IMG = "examples/valley.png"

    class FakeTty(io.StringIO):
        def isatty(self):
            return True

    def run_on_terminal(self, *argv, term="xterm-256color"):
        out, err = self.FakeTty(), io.StringIO()
        env = dict(os.environ, TERM=term)
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_auto_color_is_off_when_writing_a_file(self):
        # stdout is a terminal here; the escape codes still must not end up
        # in the file
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.txt"
            code, out, err = self.run_on_terminal(
                "image", self.IMG, "-w", "10", "--format", "blocks", "-o", str(path)
            )
            self.assertEqual(code, 0, err)
            self.assertNotIn("\x1b[", path.read_text())

    def test_explicit_color_is_kept_in_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.ans"
            code, out, err = self.run_on_terminal(
                "image", self.IMG, "-w", "10", "--format", "blocks",
                "--color", "24bit", "-o", str(path),
            )
            self.assertEqual(code, 0, err)
            self.assertIn("\x1b[38;2;", path.read_text())

    def test_dumb_terminal_gets_no_color(self):
        args = ("image", self.IMG, "-w", "10", "--format", "blocks")
        code, out, err = self.run_on_terminal(*args, term="dumb")
        self.assertEqual(code, 0, err)
        self.assertNotIn("\x1b[", out)
        code, out, err = self.run_on_terminal(*args, term="xterm-256color")
        self.assertEqual(code, 0, err)
        self.assertIn("\x1b[38;2;", out)


class TestStdinDecoding(unittest.TestCase):
    def render_stdin(self, data: bytes):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(sys, "stdin", mock.Mock(buffer=io.BytesIO(data))):
            code = cli.main(["text", "-", "-f", "standard", "-w", "100"])
        self.assertEqual(code, 0, err)
        return out.getvalue()

    def test_invalid_utf8_falls_back_to_latin1(self):
        # 0xff has no meaning in UTF-8; the byte used to escape as a traceback
        expected = load_font("standard").render("hello", width=100)
        self.assertEqual(self.render_stdin(b"hel\xfflo"), expected + "\n")

    def test_latin1_umlauts_render(self):
        expected = load_font("standard").render("Grüße", width=100)
        self.assertEqual(self.render_stdin("Grüße".encode("latin-1")), expected + "\n")
        self.assertEqual(self.render_stdin("Grüße".encode("utf-8")), expected + "\n")

    def test_text_stdin_without_binary_buffer(self):
        # text-only stdin (StringIO, as in embedded interpreters) still works
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(sys, "stdin", io.StringIO("piped\n")):
            code = cli.main(["text", "-", "-f", "mini", "-w", "40"])
        self.assertEqual(code, 0)
        self.assertIn("_", out.getvalue())


class TestDemoCommand(unittest.TestCase):
    def test_demo_runs(self):
        code, out, err = run_cli("demo", "--seed", "1")
        self.assertEqual(code, 0, err)
        self.assertIn("fonts discovered", out)

    def test_demo_seed_is_deterministic(self):
        first = run_cli("demo", "--seed", "3")
        second = run_cli("demo", "--seed", "3")
        self.assertEqual(first[1], second[1])
        self.assertNotEqual(run_cli("demo", "--seed", "3")[1],
                            run_cli("demo", "--seed", "4")[1])


if __name__ == "__main__":
    unittest.main()
