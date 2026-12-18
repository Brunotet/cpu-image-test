"""Offline tests (PIL/numpy only; opencv test is skipped if cv2 is missing).
Run: python3 -I tools/test_real_item.py   (from repo root, with tools/ on sys.path)"""
import base64, io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageDraw
import real_item as R


def photo():
    """Synthetic 'photo': blue-ish bg with a red ellipse+orange square object."""
    im = Image.new("RGB", (400, 300), (30, 60, 140))
    d = ImageDraw.Draw(im)
    d.ellipse((100, 60, 300, 240), fill=(220, 30, 30))
    d.rectangle((170, 120, 230, 180), fill=(250, 160, 20))
    return im


def fake_remover(im):
    """Stands in for rembg: alpha = 0 where pixel is the background colour."""
    a = np.array(im.convert("RGBA"))
    bgm = (abs(a[..., 0].astype(int) - 30) < 6) & (abs(a[..., 2].astype(int) - 140) < 6)
    a[..., 3] = np.where(bgm, 0, 255)
    return Image.fromarray(a, "RGBA")


def png_bytes(im):
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


class T(unittest.TestCase):
    def test_cutout(self):
        cut = R.make_cutout(R.open_image(png_bytes(photo())), fake_remover)
        self.assertLessEqual(abs(cut.width - 201), 8)   # cropped to ellipse bbox (edge cleanup trims a few px)
        self.assertLessEqual(abs(cut.height - 181), 8)
        self.assertEqual(cut.getpixel((cut.width // 2, cut.height // 2))[3], 255)
        self.assertEqual(cut.getpixel((0, 0))[3], 0)

    def test_bad_cutouts_rejected(self):
        full = lambda im: Image.new("RGBA", im.size, (1, 2, 3, 255))
        empty = lambda im: Image.new("RGBA", im.size, (1, 2, 3, 0))
        for r in (full, empty):
            with self.assertRaises(ValueError):
                R.make_cutout(R.open_image(png_bytes(photo())), r)

    def test_placement_inside_and_rule(self):
        for (W, H, cw, ch) in [(1024, 768, 200, 180), (768, 768, 50, 600), (1024, 576, 900, 100), (768, 1024, 10, 10)]:
            x, y, w, h = R.placement_box(W, H, cw, ch)
            self.assertTrue(0 <= x and 0 <= y and x + w <= W and y + h <= H, (W, H, x, y, w, h))
            self.assertLessEqual(w, R.ITEM_MAX_W * W + 1)
            self.assertLessEqual(h, R.ITEM_H * H + 1)
        x, y, w, h = R.placement_box(1000, 1000, 100, 100)
        self.assertEqual((w, h), (400, 400))
        self.assertGreater(x + w / 2, 500)   # right of centre

    def test_paste_is_untouched(self):
        cut = R.make_cutout(R.open_image(png_bytes(photo())), fake_remover)
        gen = Image.new("RGB", (768, 768), (200, 200, 200))
        out, (x, y, w, h) = R.paste_cutout(gen, cut)
        self.assertEqual(out.size, gen.size)
        # compare pasted region with directly resized cutout composited on same bg
        exp = Image.new("RGBA", (w, h), (200, 200, 200, 255))
        exp.alpha_composite(cut.resize((w, h), Image.LANCZOS))
        self.assertTrue(np.array_equal(np.array(out.crop((x, y, x + w, y + h))), np.array(exp.convert("RGB"))))
        # outside the box the generated image is unchanged
        o, g = np.array(out), np.array(gen)
        m = np.ones(o.shape[:2], bool); m[y:y + h, x:x + w] = False
        self.assertTrue(np.array_equal(o[m], g[m]))

    def test_full_flow_and_fallbacks(self):
        with tempfile.TemporaryDirectory() as t:
            shots = [{"n": 1, "who": "A", "p": "waves", "w": 768, "h": 768},
                     {"n": 2, "who": "A", "p": "holds a cup", "w": 768, "h": 768, "real_url": "http://x/ok.png",
                      "credit": {"source": "Wikimedia", "author": "Jane", "license": "CC0", "page": "http://p"}},
                     {"n": 3, "who": "A", "p": "x", "real_url": "http://x/bad.png"},
                     {"n": 4, "who": "A", "p": "y", "real_url": "http://x/missingimg.png", "credit": "s"}]
            sp = os.path.join(t, "shots.json"); json.dump(shots, open(sp, "w"))
            def fetch(u):
                if "ok" in u or "missingimg" in u: return png_bytes(photo())
                raise IOError("404")
            work = os.path.join(t, "work")
            man = R.cmd_prepare(sp, work, fake_remover, fetch)
            self.assertEqual(sorted(man), ["2", "4"])
            fin = json.load(open(os.path.join(work, "shots_final.json")))
            self.assertNotIn("ref_b64", fin[0]); self.assertEqual(fin[0]["p"], "waves")   # untouched shot
            self.assertNotIn("ref_b64", fin[2]); self.assertEqual(fin[2]["p"], "x")       # failed shot
            self.assertIn("ref_b64", fin[1]); self.assertTrue(fin[1]["p"].startswith("holds a cup"))
            Image.open(io.BytesIO(base64.b64decode(fin[1]["ref_b64"]))).verify()
            self.assertEqual(json.loads(base64.b64decode(open(os.path.join(work, "shots_final.b64")).read())), fin)
            # kernel output: shots 1,2 present, 4 missing -> falls back
            kout = os.path.join(t, "kout", "out"); os.makedirs(kout)
            for n in ("01", "02"):
                Image.new("RGB", (768, 768), (90, 90, 90)).save(os.path.join(kout, n + ".jpg"))
            before1 = open(os.path.join(kout, "01.jpg"), "rb").read()
            ep = os.path.join(t, "ep")
            cr = R.cmd_composite(work, os.path.join(t, "kout"), ep)
            self.assertEqual([c["shot"] for c in cr], [2])
            self.assertEqual(open(os.path.join(kout, "01.jpg"), "rb").read(), before1)
            self.assertTrue(os.path.exists(os.path.join(ep, "cut_2.png")))
            self.assertFalse(os.path.exists(os.path.join(ep, "cut_4.png")))
            c = json.load(open(os.path.join(ep, "credits.json")))
            self.assertEqual(c[0]["license"], "CC0"); self.assertEqual(c[0]["author"], "Jane")
            self.assertEqual(c[0]["page"], "http://p"); self.assertEqual(c[0]["source"], "Wikimedia")
            im = Image.open(os.path.join(kout, "02.jpg")); self.assertEqual(im.size, (768, 768))
            self.assertGreater(np.array(im)[..., 0][500:700, 500:700].max(), 150)   # red item pasted

    def test_no_real_items_is_noop(self):
        with tempfile.TemporaryDirectory() as t:
            sp = os.path.join(t, "s.json"); json.dump([{"n": 1, "p": "a"}], open(sp, "w"))
            R.cmd_prepare(sp, os.path.join(t, "w"), fake_remover, lambda u: b"")
            ep = os.path.join(t, "ep")
            self.assertEqual(R.cmd_composite(os.path.join(t, "w"), t, ep), [])
            self.assertFalse(os.path.exists(ep))

    def test_ssrf_guard(self):
        for u in ("http://127.0.0.1/a.png", "file:///etc/passwd", "http://localhost/x", "ftp://a/b"):
            with self.assertRaises(Exception):
                R.download(u)

    def test_find_generated(self):
        with tempfile.TemporaryDirectory() as t:
            for f in ("07.jpg", "12.jpg"): open(os.path.join(t, f), "w").close()
            self.assertTrue(R.find_generated(t, 7).endswith("07.jpg"))
            self.assertIsNone(R.find_generated(t, 8))

    def test_detect(self):
        try:
            import cv2  # noqa
        except ImportError:
            self.skipTest("no cv2")
        rng = np.random.RandomState(1)
        tex = Image.fromarray((rng.rand(240, 240, 3) * 255).astype("uint8"), "RGB").convert("RGBA")
        mask = Image.new("L", tex.size, 0); ImageDraw.Draw(mask).ellipse((0, 0, 239, 239), fill=255)
        tex.putalpha(mask)
        gen = Image.new("RGB", (768, 768), (180, 190, 200))
        small = tex.resize((120, 120), Image.LANCZOS)
        g = gen.convert("RGBA"); g.alpha_composite(small, (150, 300)); gen = g.convert("RGB")
        box = R.detect_box(gen, tex)
        self.assertIsNotNone(box)
        x, y, w, h = box
        self.assertLess(abs(x - 150), 15); self.assertLess(abs(y - 300), 15); self.assertLess(abs(w - 120), 15)
        self.assertIsNone(R.detect_box(Image.new("RGB", (768, 768), (10, 10, 10)), tex))


if __name__ == "__main__":
    unittest.main()
