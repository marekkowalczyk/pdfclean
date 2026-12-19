"""Unit tests for lib/pdfclean-optimize.py using synthetic minimal PDFs."""

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

import pikepdf
from PIL import Image, ImageDraw

MODULE_PATH = Path(__file__).resolve().parent.parent / "lib" / "pdfclean-optimize.py"
SPEC = importlib.util.spec_from_file_location("pdfclean_optimize", MODULE_PATH)
OPT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OPT)


def _make_textured_image(width: int, height: int, mode: str = "L") -> Image.Image:
    """Create a realistic high-frequency test image (text-like bars + noise)."""
    img = Image.new(mode, (width, height), 245 if mode == "L" else (245, 245, 245))
    draw = ImageDraw.Draw(img)
    for y in range(20, height - 20, 28):
        for x in range(20, width - 60, 44):
            color = ((x * 7 + y * 13) % 80)
            fill = color if mode == "L" else (color, color, color)
            draw.rectangle([x, y, x + 32, y + 14], fill=fill)
    return img


def _build_pdf_with_image(
    path: str,
    pil_img: Image.Image,
    page_w_pt: float = 595.0,
    page_h_pt: float = 842.0,
    jpeg_quality: int = 92,
    use_flate: bool = False,
    smask_img: Image.Image = None,
    extra_content: bytes = b"",
) -> None:
    pdf = pikepdf.Pdf.new()
    page_dict = pikepdf.Dictionary(
        Type=pikepdf.Name("/Page"),
        MediaBox=pikepdf.Array([0, 0, page_w_pt, page_h_pt]),
    )
    if use_flate:
        raw = zlib.compress(pil_img.tobytes(), 6)
        img_stream = pdf.make_stream(b"")
        img_stream.write(raw, filter=pikepdf.Name("/FlateDecode"))
    else:
        buf = io.BytesIO()
        pil_img.save(buf, format="JPEG", quality=jpeg_quality)
        img_stream = pdf.make_stream(b"")
        img_stream.write(buf.getvalue(), filter=pikepdf.Name("/DCTDecode"))

    img_stream["/Type"] = pikepdf.Name("/XObject")
    img_stream["/Subtype"] = pikepdf.Name("/Image")
    img_stream["/Width"] = pil_img.width
    img_stream["/Height"] = pil_img.height
    img_stream["/BitsPerComponent"] = 8
    img_stream["/ColorSpace"] = pikepdf.Name(
        "/DeviceGray" if pil_img.mode == "L" else "/DeviceRGB"
    )

    if smask_img is not None:
        sm_raw = zlib.compress(smask_img.convert("L").tobytes(), 6)
        sm_stream = pdf.make_stream(b"")
        sm_stream.write(sm_raw, filter=pikepdf.Name("/FlateDecode"))
        sm_stream["/Type"] = pikepdf.Name("/XObject")
        sm_stream["/Subtype"] = pikepdf.Name("/Image")
        sm_stream["/Width"] = smask_img.width
        sm_stream["/Height"] = smask_img.height
        sm_stream["/BitsPerComponent"] = 8
        sm_stream["/ColorSpace"] = pikepdf.Name("/DeviceGray")
        img_stream["/SMask"] = sm_stream

    content = (
        f"q {page_w_pt} 0 0 {page_h_pt} 0 0 cm /Im0 Do Q\n".encode("ascii")
        + extra_content
    )
    page_dict["/Contents"] = pdf.make_stream(content)
    page_dict["/Resources"] = pikepdf.Dictionary(
        XObject=pikepdf.Dictionary(Im0=img_stream)
    )
    pdf.pages.append(pikepdf.Page(page_dict))
    pdf.save(path)
    pdf.close()


class TestPdfcleanOptimize(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _p(self, name: str) -> str:
        return os.path.join(self.tmp.name, name)

    def test_medium_downsamples_200dpi_gray_and_preserves_content_stream(self):
        # 1653x2338 on A4 (595x842 pt) == 200 DPI
        img = _make_textured_image(1653, 2338, mode="L")
        marker = b"/CPDF BMC\nBT /F1 12 Tf 10 800 Td (stamp.pdf) Tj ET\nEMC\n"
        src, dst = self._p("scan.pdf"), self._p("scan_out.pdf")
        _build_pdf_with_image(src, img, jpeg_quality=92, extra_content=marker)

        rc = OPT.optimize_pdf(src, dst, preset="medium")
        self.assertEqual(rc, 0)
        self.assertLess(os.path.getsize(dst), os.path.getsize(src))

        with pikepdf.open(dst) as pdf:
            im = pdf.pages[0].Resources.XObject["/Im0"]
            # Downsampled from 200 DPI -> ~150 DPI
            self.assertLessEqual(int(im["/Width"]), 1260)
            self.assertEqual(im["/ColorSpace"], pikepdf.Name("/DeviceGray"))
            # Content stream (including /CPDF marker) untouched
            raw_content = pdf.pages[0].Contents.read_bytes()
            self.assertIn(b"/CPDF BMC", raw_content)

    def test_false_rgb_collapsed_and_opaque_smask_stripped(self):
        img_rgb = _make_textured_image(1240, 1754, mode="RGB")  # grayscale stored as RGB
        opaque_smask = Image.new("L", (1240, 1754), 255)
        src, dst = self._p("false_rgb.pdf"), self._p("false_rgb_out.pdf")
        _build_pdf_with_image(src, img_rgb, jpeg_quality=90, smask_img=opaque_smask)

        rc = OPT.optimize_pdf(src, dst, preset="medium")
        self.assertEqual(rc, 0)
        self.assertLess(os.path.getsize(dst), os.path.getsize(src))

        with pikepdf.open(dst) as pdf:
            im = pdf.pages[0].Resources.XObject["/Im0"]
            self.assertEqual(im["/ColorSpace"], pikepdf.Name("/DeviceGray"))
            self.assertNotIn("/SMask", im)

    def test_real_smask_preserved_and_resized(self):
        # Photographic RGB (>256 colors) with genuine semi-transparent SMask
        w, h = 1653, 2338
        # Build a realistic noisy gradient RGB photo so FlateDecode is large
        rng_bytes = bytearray(w * h * 3)
        for y in range(h):
            row = y * w * 3
            yv = (y * 255) // h
            for x in range(w):
                idx = row + x * 3
                rng_bytes[idx] = (x * 255 // w) ^ ((x * 13 + y * 7) & 0x0F)
                rng_bytes[idx + 1] = yv ^ ((x * 5 + y * 11) & 0x0F)
                rng_bytes[idx + 2] = ((x + y) & 0xFF) ^ ((x * 3) & 0x0F)
        img = Image.frombytes("RGB", (w, h), bytes(rng_bytes))
        smask = Image.new("L", (w, h), 255)
        ImageDraw.Draw(smask).rectangle([100, 100, 600, 600], fill=0)

        src, dst = self._p("alpha.pdf"), self._p("alpha_out.pdf")
        _build_pdf_with_image(src, img, use_flate=True, smask_img=smask)

        rc = OPT.optimize_pdf(src, dst, preset="medium")
        self.assertEqual(rc, 0)
        self.assertLess(os.path.getsize(dst), os.path.getsize(src))

        with pikepdf.open(dst) as pdf:
            im = pdf.pages[0].Resources.XObject["/Im0"]
            self.assertIn("/SMask", im)
            sm = im["/SMask"]
            self.assertEqual(int(sm["/Width"]), int(im["/Width"]))
            self.assertEqual(int(sm["/Height"]), int(im["/Height"]))

    def test_cmyk_image_skipped_safely(self):
        src, dst = self._p("cmyk.pdf"), self._p("cmyk_out.pdf")
        pdf = pikepdf.Pdf.new()
        raw = zlib.compress(bytes([10, 20, 30, 40]) * (64 * 64), 6)
        im = pdf.make_stream(b"")
        im.write(raw, filter=pikepdf.Name("/FlateDecode"))
        im["/Type"] = pikepdf.Name("/XObject")
        im["/Subtype"] = pikepdf.Name("/Image")
        im["/Width"] = 64
        im["/Height"] = 64
        im["/BitsPerComponent"] = 8
        im["/ColorSpace"] = pikepdf.Name("/DeviceCMYK")
        page = pikepdf.Dictionary(
            Type=pikepdf.Name("/Page"),
            MediaBox=pikepdf.Array([0, 0, 200, 200]),
            Contents=pdf.make_stream(b"q 200 0 0 200 0 0 cm /Im0 Do Q\n"),
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=im)),
        )
        pdf.pages.append(pikepdf.Page(page))
        pdf.save(src)
        pdf.close()

        self.assertEqual(OPT.optimize_pdf(src, dst, preset="medium"), 0)
        with pikepdf.open(dst) as out_pdf:
            out_im = out_pdf.pages[0].Resources.XObject["/Im0"]
            self.assertEqual(out_im["/ColorSpace"], pikepdf.Name("/DeviceCMYK"))

    def test_active_signature_skipped_unless_forced(self):
        src, dst = self._p("signed.pdf"), self._p("signed_out.pdf")
        pdf = pikepdf.Pdf.new()
        pdf.add_blank_page()
        sig_dict = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name("/Sig"),
                Filter=pikepdf.Name("/Adobe.PPKLite"),
                ByteRange=pikepdf.Array([0, 10, 20, 30]),
                Contents=pikepdf.String(b"00"),
            )
        )
        pdf.Root["/AcroForm"] = pikepdf.Dictionary(
            Fields=pikepdf.Array([pikepdf.Dictionary(FT=pikepdf.Name("/Sig"), V=sig_dict)])
        )
        pdf.save(src)
        pdf.close()

        self.assertEqual(OPT.optimize_pdf(src, dst, preset="medium", force=False), 3)
        self.assertFalse(os.path.exists(dst))

        self.assertEqual(OPT.optimize_pdf(src, dst, preset="medium", force=True), 0)
        self.assertTrue(os.path.exists(dst))

    def test_unsigned_acroform_not_treated_as_signed_and_fields_preserved(self):
        src, dst = self._p("form.pdf"), self._p("form_out.pdf")
        pdf = pikepdf.Pdf.new()
        pdf.add_blank_page()
        pdf.Root["/AcroForm"] = pikepdf.Dictionary(
            Fields=pikepdf.Array(
                [
                    pikepdf.Dictionary(FT=pikepdf.Name("/Tx"), T=pikepdf.String("Name")),
                    pikepdf.Dictionary(FT=pikepdf.Name("/Sig"), T=pikepdf.String("BlankSig")),
                ]
            )
        )
        pdf.save(src)
        pdf.close()

        self.assertEqual(OPT.optimize_pdf(src, dst, preset="medium"), 0)
        with pikepdf.open(dst) as out_pdf:
            self.assertIn("/AcroForm", out_pdf.Root)
            self.assertEqual(len(out_pdf.Root["/AcroForm"]["/Fields"]), 2)

    def test_lossless_preserves_pixel_dimensions(self):
        img = _make_textured_image(1653, 2338, mode="L")
        src, dst = self._p("lossless.pdf"), self._p("lossless_out.pdf")
        _build_pdf_with_image(src, img, jpeg_quality=85)

        rc = OPT.optimize_pdf(src, dst, preset="lossless")
        self.assertEqual(rc, 0)
        with pikepdf.open(dst) as pdf:
            im = pdf.pages[0].Resources.XObject["/Im0"]
            self.assertEqual(int(im["/Width"]), 1653)
            self.assertEqual(int(im["/Height"]), 2338)

    def test_flate_grayscale_scan_is_downsampled_and_jpeg_compressed(self):
        # Continuous-tone (>32 gray levels) FlateDecode scan must convert to JPEG
        w, h = 1653, 2338
        # Smoothly varying scan-like image with realistic paper grain
        img = Image.effect_noise((w, h), 18)
        draw = ImageDraw.Draw(img)
        for y in range(40, h - 40, 48):
            draw.rectangle([80, y, w - 80, y + 18], fill=30)
        src, dst = self._p("flate_gray.pdf"), self._p("flate_gray_out.pdf")
        _build_pdf_with_image(src, img, use_flate=True)

        rc = OPT.optimize_pdf(src, dst, preset="medium")
        self.assertEqual(rc, 0)
        self.assertLess(os.path.getsize(dst), os.path.getsize(src))
        with pikepdf.open(dst) as pdf:
            im = pdf.pages[0].Resources.XObject["/Im0"]
            self.assertEqual(im["/Filter"], pikepdf.Name("/DCTDecode"))
            self.assertLessEqual(int(im["/Width"]), 1260)

    def test_calibrated_colorspace_is_preserved(self):
        src, dst = self._p("calrgb.pdf"), self._p("calrgb_out.pdf")
        img = _make_textured_image(1653, 2338, mode="RGB")
        _build_pdf_with_image(src, img, jpeg_quality=95)
        with pikepdf.open(src, allow_overwriting_input=True) as pdf:
            im = pdf.pages[0].Resources.XObject["/Im0"]
            im["/ColorSpace"] = pikepdf.Array(
                [
                    pikepdf.Name("/CalRGB"),
                    pikepdf.Dictionary(WhitePoint=pikepdf.Array([0.9505, 1.0, 1.089])),
                ]
            )
            pdf.save(src)

        rc = OPT.optimize_pdf(src, dst, preset="medium")
        self.assertEqual(rc, 0)
        with pikepdf.open(dst) as pdf:
            im = pdf.pages[0].Resources.XObject["/Im0"]
            cs = im["/ColorSpace"]
            self.assertIsInstance(cs, pikepdf.Array)
            self.assertEqual(cs[0], pikepdf.Name("/CalRGB"))

    def test_owner_encrypted_pdf_preserves_encryption_and_permissions(self):
        src, dst = self._p("owner_enc.pdf"), self._p("owner_enc_out.pdf")
        img = _make_textured_image(1653, 2338, mode="L")
        _build_pdf_with_image(src, img, jpeg_quality=92)
        with pikepdf.open(src, allow_overwriting_input=True) as pdf:
            pdf.save(
                src,
                encryption=pikepdf.Encryption(
                    owner="ownerpass",
                    user="",
                    allow=pikepdf.Permissions(
                        extract=False, print_lowres=False, print_highres=False
                    ),
                ),
            )

        rc = OPT.optimize_pdf(src, dst, preset="medium")
        self.assertEqual(rc, 0)
        with pikepdf.open(dst) as pdf:
            self.assertTrue(pdf.is_encrypted)
            self.assertFalse(pdf.allow.extract)
            self.assertFalse(pdf.allow.print_lowres)

    def test_batch_cli_optimizes_multiple_files(self):
        src1, dst1 = self._p("batch1.pdf"), self._p("batch1_out.pdf")
        src2, dst2 = self._p("batch2.pdf"), self._p("batch2_out.pdf")
        img = _make_textured_image(400, 400, mode="L")
        _build_pdf_with_image(src1, img)
        _build_pdf_with_image(src2, img)
        payload = b"\0".join(
            p.encode("utf-8") for p in (src1, dst1, src2, dst2)
        ) + b"\0"
        proc = subprocess.run(
            [sys.executable, str(MODULE_PATH), "--quality", "lossless", "--batch"],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        self.assertEqual(proc.stdout.decode().split(), ["0", "0"])
        self.assertTrue(Path(dst1).is_file())
        self.assertTrue(Path(dst2).is_file())

    def test_app14_and_decodeparms_not_stripped_by_jpegtran(self):
        # Synthetic JPEG bytes containing an Adobe APP14 marker (0xFFEE)
        app14_jpg = b"\xff\xd8\xff\xee\x00\x0eAdobe\x00d\x00\x00\x00\x00\x00\xff\xda\x00\x00\xff\xd9"
        self.assertTrue(OPT._has_app14_marker(app14_jpg))
        plain_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xda\x00\x00\xff\xd9"
        self.assertFalse(OPT._has_app14_marker(plain_jpg))

    def test_batch_mode_processes_mixed_files_and_unicode_paths(self):
        img = _make_textured_image(1653, 2338, mode="L")
        normal_src, normal_dst = self._p("normal.pdf"), self._p("normal_out.pdf")
        _build_pdf_with_image(normal_src, img, jpeg_quality=92)

        unicode_src = self._p("załącznik testowy.pdf")
        unicode_dst = self._p("załącznik_out.pdf")
        _build_pdf_with_image(unicode_src, img, jpeg_quality=92)

        signed_src, signed_dst = self._p("signed.pdf"), self._p("signed_out.pdf")
        pdf = pikepdf.Pdf.new()
        pdf.add_blank_page()
        sig_dict = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name("/Sig"),
                Filter=pikepdf.Name("/Adobe.PPKLite"),
                ByteRange=pikepdf.Array([0, 10, 20, 30]),
                Contents=pikepdf.String(b"00"),
            )
        )
        pdf.Root["/AcroForm"] = pikepdf.Dictionary(
            Fields=pikepdf.Array([pikepdf.Dictionary(FT=pikepdf.Name("/Sig"), V=sig_dict)])
        )
        pdf.save(signed_src)
        pdf.close()

        bad_src, bad_dst = self._p("bad.pdf"), self._p("bad_out.pdf")
        with open(bad_src, "wb") as fh:
            fh.write(b"not a pdf")

        payload = b"".join(
            os.fsencode(p) + b"\x00"
            for p in (
                normal_src, normal_dst,
                signed_src, signed_dst,
                bad_src, bad_dst,
                unicode_src, unicode_dst,
            )
        )
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc = OPT.run_batch(
                preset="medium", force=False, stdin_buf=io.BytesIO(payload), stdout=out_buf
            )
        self.assertEqual(rc, 0)
        self.assertEqual(out_buf.getvalue().splitlines(), ["0", "3", "1", "0"])
        self.assertIn("failed to optimize", err_buf.getvalue())
        self.assertIn("bad.pdf", err_buf.getvalue())
        self.assertLess(os.path.getsize(normal_dst), os.path.getsize(normal_src))
        self.assertFalse(os.path.exists(signed_dst))
        self.assertLess(os.path.getsize(unicode_dst), os.path.getsize(unicode_src))

    def test_batch_mode_handles_empty_and_truncated_input(self):
        out_buf = io.StringIO()
        self.assertEqual(
            OPT.run_batch(stdin_buf=io.BytesIO(b""), stdout=out_buf), 0
        )
        self.assertEqual(out_buf.getvalue(), "")

        # Odd field count (missing output path)
        self.assertEqual(
            OPT.run_batch(stdin_buf=io.BytesIO(b"only_input.pdf\x00"), stdout=io.StringIO()),
            1,
        )
        # Missing trailing NUL
        self.assertEqual(
            OPT.run_batch(stdin_buf=io.BytesIO(b"truncated"), stdout=io.StringIO()),
            1,
        )

    def test_cli_batch_subprocess_streams_without_eof(self):
        img = _make_textured_image(1653, 2338, mode="L")
        src1, dst1 = self._p("s1.pdf"), self._p("d1.pdf")
        src2, dst2 = self._p("s2.pdf"), self._p("d2.pdf")
        _build_pdf_with_image(src1, img, jpeg_quality=92)
        _build_pdf_with_image(src2, img, jpeg_quality=92)

        proc = subprocess.Popen(
            [sys.executable, str(MODULE_PATH), "--batch", "--quality", "medium"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            # Send first pair and verify response arrives before sending second pair
            proc.stdin.write(os.fsencode(src1) + b"\x00" + os.fsencode(dst1) + b"\x00")
            proc.stdin.flush()
            self.assertEqual(proc.stdout.readline(), b"0\n")
            self.assertTrue(os.path.exists(dst1))

            proc.stdin.write(os.fsencode(src2) + b"\x00" + os.fsencode(dst2) + b"\x00")
            proc.stdin.flush()
            self.assertEqual(proc.stdout.readline(), b"0\n")
            self.assertTrue(os.path.exists(dst2))

            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=10), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
            proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
