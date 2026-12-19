#!/usr/bin/env python3
"""Surgical PDF image and structure optimizer for pdfclean.

Modifies only /Subtype /Image XObject streams in place (preserving page content
streams, OCR text layers, pdfstamp/pdfrem markers, fonts, bookmarks, and
AcroForms byte-for-byte) and rewrites PDF structure with compressed object
streams.

Exit codes:
  0  optimized output written
  1  error
  3  active digital signature detected (skipped unless --force)
"""

import argparse
import io
import math
import os
import shutil
import subprocess
import sys
from typing import Optional
import zlib

import pikepdf
from PIL import Image, ImageChops

PRESETS = {
    "lossless": (None, None),
    "high": (200, 80),
    "medium": (150, 70),
    "low": (120, 60),
}

SKIP_FILTERS = ("JPXDecode", "JBIG2Decode", "CCITTFaxDecode")
SKIP_COLORSPACES = ("CMYK", "Separation", "DeviceN", "Indexed", "Lab")
DOWNSAMPLE_THRESHOLD = 1.05
MIN_IMAGE_DIM = 32
GRAY_TOLERANCE = 8


def has_active_signature(pdf: pikepdf.Pdf) -> bool:
    """Return True if the PDF carries a signed signature dictionary."""
    for obj in pdf.objects:
        if isinstance(obj, pikepdf.Dictionary) and "/ByteRange" in obj:
            if obj.get("/Type") == "/Sig" or "/Contents" in obj:
                return True
    return False


def _mat_mul(a, b):
    return [
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    ]


def collect_image_placements(pdf: pikepdf.Pdf) -> dict:
    """Map image objgen -> largest rendered (width_pt, height_pt) across pages."""
    placements = {}

    def walk(stream_owner, resources, init_ctm, visited_forms):
        stack = [init_ctm]
        ctm = init_ctm
        try:
            ops = pikepdf.parse_content_stream(stream_owner)
        except Exception:
            return
        xobjs = resources.get("/XObject", {}) if resources else {}
        for operands, operator in ops:
            op = str(operator)
            if op == "q":
                stack.append(list(ctm))
            elif op == "Q":
                if len(stack) > 1:
                    ctm = stack.pop()
            elif op == "cm" and len(operands) == 6:
                try:
                    m = [float(x) for x in operands]
                except Exception:
                    continue
                ctm = _mat_mul(m, ctm)
            elif op == "Do" and len(operands) == 1:
                xobj = xobjs.get(str(operands[0]))
                if not isinstance(xobj, pikepdf.Stream):
                    continue
                subtype = xobj.get("/Subtype")
                if subtype == "/Image":
                    w_pt = math.hypot(ctm[0], ctm[1])
                    h_pt = math.hypot(ctm[2], ctm[3])
                    oid = xobj.objgen
                    prev = placements.get(oid)
                    if prev is None or (w_pt * h_pt) > (prev[0] * prev[1]):
                        placements[oid] = (w_pt, h_pt)
                elif subtype == "/Form":
                    fid = xobj.objgen
                    if fid in visited_forms:
                        continue
                    form_res = xobj.get("/Resources", resources)
                    fm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
                    if "/Matrix" in xobj:
                        try:
                            fm = [float(x) for x in xobj["/Matrix"]]
                        except Exception:
                            pass
                    walk(xobj, form_res, _mat_mul(fm, ctm), visited_forms | {fid})

    for page in pdf.pages:
        walk(page, page.obj.get("/Resources"), [1.0, 0.0, 0.0, 1.0, 0.0, 0.0], set())
    return placements


def _is_unsupported_colorspace(cs) -> bool:
    if cs is None:
        return False
    cs_str = str(cs)
    if any(tok in cs_str for tok in SKIP_COLORSPACES):
        return True
    if isinstance(cs, pikepdf.Array) and len(cs) >= 2 and str(cs[0]) == "/ICCBased":
        icc = cs[1]
        if isinstance(icc, pikepdf.Stream):
            try:
                if int(icc.get("/N", 0)) not in (1, 3):
                    return True
            except Exception:
                return True
    return False


def is_effectively_grayscale(img_rgb: Image.Image, tol: int = GRAY_TOLERANCE) -> bool:
    """Return True if an RGB image has negligible chroma across all pixels."""
    thumb = img_rgb.resize((min(256, img_rgb.width), min(256, img_rgb.height)))
    r, g, b = thumb.split()
    if ImageChops.difference(r, g).getextrema()[1] > tol:
        return False
    if ImageChops.difference(r, b).getextrema()[1] > tol:
        return False
    r, g, b = img_rgb.split()
    return (
        ImageChops.difference(r, g).getextrema()[1] <= tol
        and ImageChops.difference(r, b).getextrema()[1] <= tol
    )


def is_opaque_smask(smask_obj: pikepdf.Stream) -> bool:
    """Return True if an /SMask stream is fully opaque (all pixels >= 254)."""
    if "/Decode" in smask_obj or "/Matte" in smask_obj:
        return False
    try:
        pim = pikepdf.PdfImage(smask_obj).as_pil_image()
        lo, _ = pim.convert("L").getextrema()
        return lo >= 254
    except Exception:
        return False


def _has_app14_marker(raw: bytes) -> bool:
    """Return True if a JPEG stream contains an Adobe APP14 marker (0xFFEE)."""
    if len(raw) < 4 or raw[:2] != b"\xff\xd8":
        return False
    pos = 2
    n = len(raw)
    while pos + 1 < n:
        if raw[pos] != 0xFF:
            return False
        while pos < n and raw[pos] == 0xFF:
            pos += 1
        if pos >= n:
            return False
        marker = raw[pos]
        pos += 1
        if marker == 0xEE:
            return True
        if marker in (0xDA, 0xD9):  # SOS or EOI
            return False
        if marker in (0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8):
            continue
        if pos + 2 > n:
            return False
        seg_len = int.from_bytes(raw[pos : pos + 2], "big")
        if seg_len < 2:
            return False
        pos += seg_len
    return False


def _jpegtran_bytes(raw: bytes, jpegtran: str) -> bytes:
    """Return losslessly Huffman-optimized JPEG bytes, or b'' on failure/no gain."""
    if not jpegtran or _has_app14_marker(raw):
        return b""
    proc = subprocess.run(
        [jpegtran, "-optimize", "-copy", "none"],
        input=raw,
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0 and 0 < len(proc.stdout) < len(raw):
        return proc.stdout
    return b""


def _try_jpegtran(obj: pikepdf.Stream, jpegtran: str) -> bool:
    """Losslessly optimize JPEG Huffman tables in place; return True if smaller."""
    if not jpegtran or obj.get("/Filter") != "/DCTDecode":
        return False
    if "/DecodeParms" in obj or _is_unsupported_colorspace(obj.get("/ColorSpace")):
        return False
    try:
        raw = obj.read_raw_bytes()
    except Exception:
        return False
    opt = _jpegtran_bytes(raw, jpegtran)
    if opt:
        obj.write(opt, filter=pikepdf.Name("/DCTDecode"))
        return True
    return False


def _optimize_lossless(pdf: pikepdf.Pdf) -> None:
    jpegtran = shutil.which("jpegtran")
    if not jpegtran:
        return
    seen = set()
    for obj in pdf.objects:
        if not isinstance(obj, pikepdf.Stream) or obj.get("/Subtype") != "/Image":
            continue
        if obj.objgen in seen:
            continue
        seen.add(obj.objgen)
        _try_jpegtran(obj, jpegtran)


def _optimize_lossy(pdf: pikepdf.Pdf, target_dpi: int, quality: int) -> None:
    placements = collect_image_placements(pdf)
    jpegtran = shutil.which("jpegtran")

    # Track /SMask references so masks are not treated as standalone photos and
    # shared masks are never mutated in place.
    smask_refcounts = {}
    for obj in pdf.objects:
        if isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == "/Image":
            sm = obj.get("/SMask")
            if isinstance(sm, pikepdf.Stream):
                smask_refcounts[sm.objgen] = smask_refcounts.get(sm.objgen, 0) + 1

    seen = set()
    for obj in list(pdf.objects):
        if not isinstance(obj, pikepdf.Stream) or obj.get("/Subtype") != "/Image":
            continue
        oid = obj.objgen
        if oid in seen or oid in smask_refcounts:
            continue
        seen.add(oid)

        if obj.get("/ImageMask") is True:
            continue
        try:
            bpc = int(obj.get("/BitsPerComponent", 8))
            w = int(obj.get("/Width", 0))
            h = int(obj.get("/Height", 0))
        except Exception:
            continue
        if bpc != 8 or w < MIN_IMAGE_DIM or h < MIN_IMAGE_DIM:
            continue

        flt_str = str(obj.get("/Filter"))
        if any(tok in flt_str for tok in SKIP_FILTERS):
            continue
        if "/Mask" in obj or "/Decode" in obj:
            continue
        orig_cs = obj.get("/ColorSpace")
        if _is_unsupported_colorspace(orig_cs):
            continue

        smask = obj.get("/SMask")
        stripped_smask = False
        has_real_smask = False
        if isinstance(smask, pikepdf.Stream):
            if "/Decode" in smask or "/Matte" in smask:
                continue
            if is_opaque_smask(smask):
                stripped_smask = True
            else:
                has_real_smask = True

        try:
            raw_img_bytes = obj.read_raw_bytes()
            orig_img_bytes = len(raw_img_bytes)
            orig_smask_bytes = (
                len(smask.read_raw_bytes()) if isinstance(smask, pikepdf.Stream) else 0
            )
        except Exception:
            continue

        eff_dpi = None
        if oid in placements:
            w_pt, h_pt = placements[oid]
            if w_pt > 1.0 and h_pt > 1.0:
                eff_dpi = max(w / (w_pt / 72.0), h / (h_pt / 72.0))

        try:
            pil = pikepdf.PdfImage(obj).as_pil_image()
        except Exception:
            continue

        alpha_ch = None
        if pil.mode == "RGBA":
            pil = pil.convert("RGB")
        elif pil.mode == "LA":
            pil = pil.convert("L")
        elif pil.mode not in ("L", "RGB"):
            continue

        if has_real_smask:
            try:
                alpha_ch = pikepdf.PdfImage(smask).as_pil_image().convert("L")
                if alpha_ch.size != pil.size:
                    continue
            except Exception:
                continue

        # Only collapse DeviceRGB -> DeviceGray so calibrated/ICC profiles are
        # never silently discarded without color conversion.
        collapsed_gray = False
        if (
            pil.mode == "RGB"
            and orig_cs == pikepdf.Name("/DeviceRGB")
            and is_effectively_grayscale(pil)
        ):
            pil = pil.convert("L")
            collapsed_gray = True

        new_w, new_h = pil.size
        downsampled = False
        if eff_dpi and eff_dpi > target_dpi * DOWNSAMPLE_THRESHOLD:
            scale = target_dpi / eff_dpi
            new_w = max(1, int(round(pil.width * scale)))
            new_h = max(1, int(round(pil.height * scale)))
            pil = pil.resize((new_w, new_h), Image.Resampling.LANCZOS)
            if alpha_ch is not None:
                alpha_ch = alpha_ch.resize((new_w, new_h), Image.Resampling.LANCZOS)
            downsampled = True

        is_jpeg_src = "DCTDecode" in flt_str
        # Photographic /FlateDecode images benefit strongly from JPEG; flat or
        # low-color diagrams stay lossless. 8-bit grayscale ("L") has at most
        # 256 possible values, so use a >32-shade threshold for continuous tone.
        if is_jpeg_src:
            use_jpeg = True
        elif pil.mode == "L":
            use_jpeg = pil.getcolors(maxcolors=33) is None
        else:
            use_jpeg = pil.getcolors(maxcolors=257) is None

        if use_jpeg:
            # When a JPEG is neither downsampled nor color-collapsed, never
            # accept a lossy re-encode that is larger than lossless jpegtran.
            lossless_jt = b""
            if (
                jpegtran
                and obj.get("/Filter") == "/DCTDecode"
                and "/DecodeParms" not in obj
                and not downsampled
                and not collapsed_gray
            ):
                lossless_jt = _jpegtran_bytes(raw_img_bytes, jpegtran)

            buf = io.BytesIO()
            pil.save(buf, format="JPEG", quality=quality, optimize=True)
            new_bytes = buf.getvalue()

            comp_smask = b""
            if has_real_smask and alpha_ch is not None:
                comp_smask = zlib.compress(alpha_ch.tobytes(), 9)

            # Compare image bytes against what we actually replace in place.
            # Opaque SMasks are stripped in both branches, and shared real
            # SMasks remain in the PDF when cloned, so only an unshared real
            # SMask replaced in place counts toward orig_compare.
            orig_compare = orig_img_bytes
            if (
                has_real_smask
                and alpha_ch is not None
                and smask_refcounts.get(smask.objgen, 0) == 1
            ):
                orig_compare += orig_smask_bytes

            if lossless_jt and len(lossless_jt) <= len(new_bytes):
                obj.write(lossless_jt, filter=pikepdf.Name("/DCTDecode"))
                if stripped_smask and "/SMask" in obj:
                    del obj["/SMask"]
            elif len(new_bytes) + len(comp_smask) < orig_compare:
                obj.write(new_bytes, filter=pikepdf.Name("/DCTDecode"))
                obj["/Width"] = new_w
                obj["/Height"] = new_h
                obj["/BitsPerComponent"] = 8
                if collapsed_gray:
                    obj["/ColorSpace"] = pikepdf.Name("/DeviceGray")
                elif orig_cs is None:
                    obj["/ColorSpace"] = pikepdf.Name(
                        "/DeviceGray" if pil.mode == "L" else "/DeviceRGB"
                    )
                for key in ("/DecodeParms", "/Decode"):
                    if key in obj:
                        del obj[key]
                if stripped_smask and "/SMask" in obj:
                    del obj["/SMask"]
                elif has_real_smask and alpha_ch is not None:
                    if smask_refcounts.get(smask.objgen, 0) > 1:
                        new_smask = pdf.make_stream(b"")
                        new_smask.write(comp_smask, filter=pikepdf.Name("/FlateDecode"))
                        new_smask["/Type"] = pikepdf.Name("/XObject")
                        new_smask["/Subtype"] = pikepdf.Name("/Image")
                        new_smask["/Width"] = new_w
                        new_smask["/Height"] = new_h
                        new_smask["/BitsPerComponent"] = 8
                        new_smask["/ColorSpace"] = pikepdf.Name("/DeviceGray")
                        obj["/SMask"] = new_smask
                    else:
                        smask.write(comp_smask, filter=pikepdf.Name("/FlateDecode"))
                        smask["/Width"] = new_w
                        smask["/Height"] = new_h
                        smask["/BitsPerComponent"] = 8
                        smask["/ColorSpace"] = pikepdf.Name("/DeviceGray")
                        for key in ("/DecodeParms", "/Decode"):
                            if key in smask:
                                del smask[key]
            else:
                if stripped_smask and "/SMask" in obj:
                    del obj["/SMask"]
                _try_jpegtran(obj, jpegtran)
        elif stripped_smask and "/SMask" in obj:
            del obj["/SMask"]


def optimize_pdf(
    in_path: str, out_path: str, preset: str = "medium", force: bool = False
) -> int:
    """Optimize in_path into out_path. Returns 0 on success, 3 if signed."""
    target_dpi, quality = PRESETS[preset]
    with pikepdf.open(in_path) as pdf:
        if not force and has_active_signature(pdf):
            return 3
        if target_dpi is None:
            _optimize_lossless(pdf)
        else:
            _optimize_lossy(pdf, target_dpi, quality)
        pdf.remove_unreferenced_resources()
        pdf.save(
            out_path,
            encryption=pdf.is_encrypted,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
            compress_streams=True,
            recompress_flate=True,
        )
    return 0


def _run_one(in_path: str, out_path: str, preset: str, force: bool) -> int:
    try:
        return optimize_pdf(in_path, out_path, preset=preset, force=force)
    except pikepdf.PasswordError:
        print(
            f"pdfclean: '{in_path}' is encrypted, skipping",
            file=sys.stderr,
            flush=True,
        )
        return 1
    except Exception as exc:
        print(
            f"pdfclean: failed to optimize '{in_path}': {exc}",
            file=sys.stderr,
            flush=True,
        )
        return 1


def _read_nul_field(stream) -> Optional[bytes]:
    """Read one NUL-terminated field from binary stream; return None at clean EOF."""
    chunks = bytearray()
    while True:
        b = stream.read(1)
        if not b:
            if not chunks:
                return None
            raise EOFError("truncated NUL-delimited record")
        if b == b"\x00":
            return bytes(chunks)
        chunks.extend(b)


def run_batch(
    preset: str = "medium",
    force: bool = False,
    stdin_buf=None,
    stdout=None,
) -> int:
    """Process NUL-delimited (in_path, out_path) pairs from stdin_buf.

    Writes one newline-terminated status code ('0', '1', or '3') per pair to
    stdout and flushes immediately so callers can stream files through a single
    Python process.
    """
    if stdin_buf is None:
        stdin_buf = sys.stdin.buffer
    if stdout is None:
        stdout = sys.stdout

    while True:
        try:
            in_raw = _read_nul_field(stdin_buf)
        except EOFError:
            return 1
        if in_raw is None:
            return 0
        try:
            out_raw = _read_nul_field(stdin_buf)
        except EOFError:
            return 1
        if out_raw is None:
            return 1

        rc = _run_one(
            os.fsdecode(in_raw), os.fsdecode(out_raw), preset=preset, force=force
        )
        stdout.write(f"{rc}\n")
        stdout.flush()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="pdfclean-optimize",
        description="Surgical PDF image and structure optimizer.",
    )
    parser.add_argument(
        "--quality",
        choices=tuple(PRESETS.keys()),
        default="medium",
        help="Compression preset (default: medium)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Process digitally signed PDFs instead of skipping them",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="Stream NUL-delimited input/output path pairs from stdin",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print backend versions and exit",
    )
    parser.add_argument("input", nargs="?")
    parser.add_argument("output", nargs="?")
    args = parser.parse_args(argv)

    if args.version:
        print(f"pikepdf {pikepdf.__version__} / Pillow {Image.__version__}")
        return 0

    if args.batch:
        if args.input or args.output:
            parser.error("input and output paths cannot be used with --batch")
        return run_batch(preset=args.quality, force=args.force)

    if not args.input or not args.output:
        parser.error("input and output paths are required")

    return _run_one(args.input, args.output, preset=args.quality, force=args.force)


if __name__ == "__main__":
    sys.exit(main())
