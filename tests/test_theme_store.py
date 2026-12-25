"""The theme store's list matches the themes, and its tool refuses what the store must not serve."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("theme_index", ROOT / "tools" / "theme_index.py")
theme_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(theme_index)


class ThemeStore(unittest.TestCase):
    def test_the_list_is_up_to_date(self):
        written = (ROOT / "themes" / "index.json").read_text(encoding="utf-8")
        self.assertEqual(written, theme_index.index(), "run python3 tools/theme_index.py")

    def refusal(self, **files):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "dusk"
            folder.mkdir()
            manifest = {"name": "Dusk", "author": "Ann", "description": "Dark.", "preview": "preview.png"}
            given = {"theme.json": json.dumps(manifest), "preview.png": "x", **files}
            for name, text in given.items():
                if text is not None:
                    (folder / name).write_text(text, encoding="utf-8")
            try:
                return "" if theme_index.index(Path(root)) else "nothing"
            except theme_index.Refused as error:
                return str(error)

    def test_a_plain_theme_is_listed(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg"/>'
        self.assertEqual(self.refusal(**{"theme.css": "a{background:url(x.png)}", "a.svg": svg}), "")

    def test_what_the_store_must_not_serve_is_refused(self):
        outside = "loads something from outside"
        for name, text, why in (
            ("theme.css", "a{background:url(https://x.test/a.png)}", outside),
            ("theme.css", "a{background:url( '//x.test/a.png')}", outside),
            ("theme.css", "@import 'x.css';", outside),
            ("theme.css", "a{background:u\\72l(x)}", outside),
            ("a.svg", "<svg><script>1</script></svg>", outside),
            ("run.js", "1", "not a kind of file"),
            (".hidden.png", "1", "not a file"),
            ("preview.png", None, "preview"),
            ("theme.json", '{"name": "Dusk"}', "no author"),
        ):
            with self.subTest(name=name, text=text):
                self.assertIn(why, self.refusal(**{name: text}))


if __name__ == "__main__":
    unittest.main()
