import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import poster  # noqa: E402

CONFIG = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
SAMPLE = ROOT / "examples" / "sample.csv"


class FormatTests(unittest.TestCase):
    def test_sales(self):
        self.assertEqual(poster.format_sales("3mil+", CONFIG), "+3 mil vendidos")
        self.assertEqual(poster.format_sales("850", CONFIG), "850 vendidos")
        self.assertEqual(poster.format_sales("", CONFIG), "")

    def test_price(self):
        self.assertEqual(poster.format_price("45,00"), "R$ 45,00")

    def test_short_title_drops_dangling_words(self):
        title = poster.short_title("Carregador Portátil Mini Power Bank 10000mAh Com 02 Saídas", CONFIG, 7)
        self.assertEqual(title, "Carregador Portátil Mini Power Bank 10000mAh")


class BuildPostTests(unittest.TestCase):
    def setUp(self):
        self.offers = poster.read_offers(SAMPLE)

    def test_reads_sample(self):
        self.assertEqual(len(self.offers), 3)

    def test_telegram_post_is_html_and_hides_commission(self):
        text = poster.build_post(self.offers[0], CONFIG, {}, "telegram")
        self.assertIn("<b>R$ 45,00</b>", text)
        self.assertIn('href="https://example.com/offer/1000000001"', text)
        self.assertNotIn("4,50", text)

    def test_whatsapp_post_has_plain_link_and_strikethrough(self):
        overrides = {"1000000001": {"old_price": "59,90"}}
        text = poster.build_post(self.offers[0], CONFIG, overrides, "whatsapp")
        self.assertIn("De ~R$ 59,90~ por *R$ 45,00*", text)
        self.assertIn("\nhttps://example.com/offer/1000000001\n", text)
        self.assertNotIn("<", text)


class PreviewRunTests(unittest.TestCase):
    def test_preview_writes_files_without_sending(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "preview"
            code = poster.main([
                str(SAMPLE),
                "--config", str(ROOT / "config.example.json"),
                "--preview-dir", str(out),
                "--log", str(Path(tmp) / "posted.json"),
                "--no-web-image",
            ])
            self.assertEqual(code, 0)
            for name in ("posts.html", "posts.txt", "whatsapp.html", "whatsapp.txt"):
                self.assertTrue((out / name).exists(), name)
            self.assertFalse((Path(tmp) / "posted.json").exists())


if __name__ == "__main__":
    unittest.main()
