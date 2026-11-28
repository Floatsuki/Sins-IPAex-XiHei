"""Build all 9 variants of the unified Sins IPAex XiHei font family (unhinted + hinted).

Generates SC, TC, and JP variants in Regular (400), SemiBold (600), and Bold (700)
weights into dist/unhinted/ and dist/hinted/, with unified vertical metrics,
unified naming, and density-attenuated anisotropic emboldening.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pathops
from fontTools.misc.transform import Transform
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.perimeterPen import PerimeterPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.roundingPen import RoundingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.ttProgram import Program

DIST_DIR = Path("dist")
UNHINTED_DIR = DIST_DIR / "unhinted"
HINTED_DIR = DIST_DIR / "hinted"
PACKAGES_DIR = DIST_DIR / "packages"
FAMILY_BASE = "Sins IPAex XiHei"
PS_BASE = "SinsIPAexXiHei"

# Unified vertical metrics (aligned to LXGW Neo XiHei Plus / XiHei MN at 2048 UPM)
UNIFIED_ASCENT = 1802
UNIFIED_DESCENT = -246
UNIFIED_LINE_GAP = 0
UNIFIED_WIN_ASCENT = 1876
UNIFIED_WIN_DESCENT = 571
UNIFIED_X_HEIGHT = 958
UNIFIED_CAP_HEIGHT = 1434
UNIFIED_VHEA_ASCENT = 1024
UNIFIED_VHEA_DESCENT = -1024

MITER_LIMIT = 2.0
SAMPLE_CHARS = ("一", "人", "國", "響", "鬱")
MANAGED_NAME_IDS = (1, 2, 3, 4, 6, 16, 17)
HINTING_TABLES = ("fpgm", "prep", "cvt ")


@dataclass(frozen=True)
class EmboldenParams:
    pre_scale: float
    dx_1000: float
    dy_1000: float
    min_atten: float
    perim_low: float
    perim_high: float
    power: float


SEMIBOLD_PARAMS = EmboldenParams(
    pre_scale=0.975,
    dx_1000=24.0,
    dy_1000=12.0,
    min_atten=0.45,
    perim_low=4000.0,
    perim_high=16000.0,
    power=1.0,
)

# Candidate B (Balanced Bold): verified against Regular & SemiBold on 64px/32px
BOLD_PARAMS = EmboldenParams(
    pre_scale=0.960,
    dx_1000=42.0,
    dy_1000=20.0,
    min_atten=0.32,
    perim_low=3500.0,
    perim_high=16000.0,
    power=0.80,
)


@dataclass(frozen=True)
class BuildSpec:
    region: str
    source_path: Path
    weight_name: str
    weight_class: int
    params: EmboldenParams | None = None

    @property
    def key(self) -> str:
        return f"{self.region}-{self.weight_name}"

    @property
    def filename(self) -> str:
        return f"{PS_BASE}-{self.region}-{self.weight_name}.ttf"

    @property
    def unhinted_path(self) -> Path:
        return UNHINTED_DIR / self.filename

    @property
    def hinted_path(self) -> Path:
        return HINTED_DIR / self.filename


BUILD_SPECS: tuple[BuildSpec, ...] = (
    BuildSpec("SC", Path("LXGWNeoXiHeiPlus.ttf"), "Regular", 400),
    BuildSpec("SC", Path("LXGWNeoXiHeiPlus.ttf"), "SemiBold", 600, SEMIBOLD_PARAMS),
    BuildSpec("SC", Path("LXGWNeoXiHeiPlus.ttf"), "Bold", 700, BOLD_PARAMS),
    BuildSpec("TC", Path("LXGWXiHeiMN.ttf"), "Regular", 400),
    BuildSpec("TC", Path("LXGWXiHeiMN.ttf"), "SemiBold", 600, SEMIBOLD_PARAMS),
    BuildSpec("TC", Path("LXGWXiHeiMN.ttf"), "Bold", 700, BOLD_PARAMS),
    BuildSpec("JP", Path("ipaexg.ttf"), "Regular", 400),
    BuildSpec("JP", Path("ipaexg.ttf"), "SemiBold", 600, SEMIBOLD_PARAMS),
    BuildSpec("JP", Path("ipaexg.ttf"), "Bold", 700, BOLD_PARAMS),
)


def compute_attenuation_factor(perimeter: float, upm: int, params: EmboldenParams) -> float:
    """Return density attenuation factor in [params.min_atten, 1.0]."""
    norm_perim = perimeter / (upm / 1000.0)
    if norm_perim <= params.perim_low:
        return 1.0
    if norm_perim >= params.perim_high:
        return params.min_atten
    t = (norm_perim - params.perim_low) / (params.perim_high - params.perim_low)
    return 1.0 - (t ** params.power) * (1.0 - params.min_atten)


def embolden_glyph_outline(
    rec_pen: RecordingPen,
    adv_width: int,
    cy: float,
    upm: int,
    params: EmboldenParams,
) -> tuple[TTGlyphPen, bool]:
    """Scale around em-box center and apply density-attenuated anisotropic emboldening."""
    perim_pen = PerimeterPen(None)
    rec_pen.replay(perim_pen)
    factor = compute_attenuation_factor(perim_pen.value, upm, params)

    dx = (params.dx_1000 * (upm / 1000.0)) * factor
    dy = (params.dy_1000 * (upm / 1000.0)) * factor
    y_ratio = dx / dy

    cx = adv_width / 2.0
    scale_t = Transform().translate(cx, cy).scale(params.pre_scale, params.pre_scale).translate(-cx, -cy)
    stretch_t = Transform(1, 0, 0, y_ratio, 0, 0).transform(scale_t)

    scaled_path = pathops.Path()
    rec_pen.replay(TransformPen(scaled_path.getPen(), stretch_t))

    used_fallback = False
    try:
        skia_path = pathops.simplify(scaled_path, fix_winding=True, clockwise=False)
        stroke_path = pathops.Path(skia_path)
        stroke_path.stroke(
            width=dx,
            cap=pathops.LineCap.BUTT_CAP,
            join=pathops.LineJoin.MITER_JOIN,
            miter_limit=MITER_LIMIT,
        )
        merged = pathops.Path()
        pathops.union([skia_path, stroke_path], merged.getPen(), fix_winding=True, clockwise=True)
        out_path = merged
    except Exception:
        used_fallback = True
        out_path = scaled_path

    tt_pen = TTGlyphPen(None)
    un_stretch_t = Transform(1, 0, 0, 1.0 / y_ratio, 0, 0)
    cu2qu_pen = Cu2QuPen(RoundingPen(tt_pen), max_err=1.0, reverse_direction=False)
    out_path.draw(TransformPen(cu2qu_pen, un_stretch_t))
    return tt_pen, used_fallback


def apply_unified_vertical_metrics(font: TTFont) -> None:
    """Align hhea, OS/2, and vhea vertical metrics across SC, TC, and JP."""
    hhea = font["hhea"]
    hhea.ascent = UNIFIED_ASCENT
    hhea.descent = UNIFIED_DESCENT
    hhea.lineGap = UNIFIED_LINE_GAP

    os2 = font["OS/2"]
    os2.version = max(os2.version, 4)
    os2.sTypoAscender = UNIFIED_ASCENT
    os2.sTypoDescender = UNIFIED_DESCENT
    os2.sTypoLineGap = UNIFIED_LINE_GAP
    os2.usWinAscent = UNIFIED_WIN_ASCENT
    os2.usWinDescent = UNIFIED_WIN_DESCENT
    os2.sxHeight = UNIFIED_X_HEIGHT
    os2.sCapHeight = UNIFIED_CAP_HEIGHT

    if "vhea" in font:
        vhea = font["vhea"]
        vhea.ascent = UNIFIED_VHEA_ASCENT
        vhea.descent = UNIFIED_VHEA_DESCENT
        vhea.lineGap = 0


def update_metadata(font: TTFont, spec: BuildSpec) -> None:
    """Update OS/2, head, and name tables while preserving upstream license IDs."""
    os2 = font["OS/2"]
    os2.usWeightClass = spec.weight_class
    if spec.weight_name == "Regular":
        os2.fsSelection = (os2.fsSelection & ~0x0020) | 0x0040 | 0x0100
        font["head"].macStyle &= ~0x0001
    elif spec.weight_name == "Bold":
        os2.fsSelection = (os2.fsSelection & ~0x0040) | 0x0020 | 0x0100
        font["head"].macStyle |= 0x0001
    else:
        os2.fsSelection = (os2.fsSelection & ~(0x0020 | 0x0040)) | 0x0100
        font["head"].macStyle &= ~0x0001

    family_typographic = f"{FAMILY_BASE} {spec.region}"
    family_gdi = (
        family_typographic if spec.weight_name == "Regular" else f"{family_typographic} {spec.weight_name}"
    )
    ps_name = f"{PS_BASE}-{spec.region}-{spec.weight_name}"
    full_name = f"{family_typographic} {spec.weight_name}"

    values = {
        1: family_gdi,
        2: spec.weight_name,
        3: ps_name,
        4: full_name,
        6: ps_name,
        16: family_typographic,
        17: spec.weight_name,
    }

    name_table = font["name"]
    name_table.names = [r for r in name_table.names if r.nameID not in MANAGED_NAME_IDS]

    for nid, val in values.items():
        name_table.setName(val, nid, 3, 1, 0x409)
        name_table.setName(val, nid, 1, 0, 0x0)


def normalize_version(raw: str) -> str:
    """Normalize and validate version string (e.g., 'v1.0.0' -> '1.0.0')."""
    clean = raw.strip().lstrip("vV")
    if not re.fullmatch(r"\d+(\.\d+)+", clean):
        raise SystemExit(f"Invalid --version '{raw}'. Expected numeric dot-separated version like 1.0.0.")
    return clean


def apply_version_metadata(font: TTFont, version: str) -> None:
    """Set head.fontRevision and nameID 5 to match the release version."""
    parts = version.split(".")
    rev_str = f"{parts[0]}.{''.join(parts[1:])}"
    font["head"].fontRevision = float(rev_str)

    ver_text = f"Version {version}"
    name_table = font["name"]
    name_table.names = [r for r in name_table.names if r.nameID != 5]
    name_table.setName(ver_text, 5, 3, 1, 0x409)
    name_table.setName(ver_text, 5, 1, 0, 0x0)


def drop_hinting(font: TTFont) -> None:
    """Strip TrueType hinting tables/bytecode and set unhinted gasp + head flags."""
    for tag in HINTING_TABLES:
        if tag in font:
            del font[tag]
    glyf = font["glyf"]
    for gname in font.getGlyphOrder():
        glyph = glyf[gname]
        if hasattr(glyph, "program") and glyph.program:
            glyph.program = Program()
    maxp = font["maxp"]
    maxp.maxZones = 1
    maxp.maxTwilightPoints = 0
    maxp.maxStorage = 0
    maxp.maxFunctionDefs = 0
    maxp.maxInstructionDefs = 0
    maxp.maxStackElements = 0
    maxp.maxSizeOfInstructions = 0

    font["head"].flags &= ~(0x0004 | 0x0010)
    if "gasp" not in font:
        font["gasp"] = newTable("gasp")
    font["gasp"].version = 1
    font["gasp"].gaspRange = {0xFFFF: 0x000F}


def find_ttfautohint() -> Path | None:
    """Locate local ttfautohint.exe first, then PATH."""
    local = Path("ttfautohint.exe")
    if local.exists():
        return local
    found = shutil.which("ttfautohint")
    return Path(found) if found else None


def run_ttfautohint(exe: Path, src_path: Path, dst_path: Path) -> None:
    """Generate hinted TTF using ttfautohint."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(exe), "-c", "-W", "-n", "-i", str(src_path), str(dst_path)],
        check=True,
    )


def build_one(
    spec: BuildSpec,
    ttfautohint_exe: Path | None,
    skip_existing: bool,
    version: str | None,
) -> int:
    """Build unhinted and (when ttfautohint is available) hinted outputs for one spec."""
    t0 = time.perf_counter()
    fallbacks = 0

    if skip_existing and spec.unhinted_path.exists():
        print(f"\n=== Skipping existing {spec.unhinted_path} ===")
    else:
        print(f"\n=== Building {spec.unhinted_path} (from {spec.source_path.name}) ===")
        font = TTFont(spec.source_path)
        apply_unified_vertical_metrics(font)
        update_metadata(font, spec)
        if version is not None:
            apply_version_metadata(font, version)

        if spec.params is not None:
            upm = font["head"].unitsPerEm
            cy = (UNIFIED_ASCENT + UNIFIED_DESCENT) / 2.0
            glyph_order = font.getGlyphOrder()
            orig_gs = font.getGlyphSet()
            glyf = font["glyf"]
            hmtx = font["hmtx"]

            recorded: dict[str, RecordingPen | None] = {}
            for gname in glyph_order:
                decomp = DecomposingRecordingPen(orig_gs)
                orig_gs[gname].draw(decomp)
                if decomp.value:
                    rec = RecordingPen()
                    decomp.replay(rec)
                    recorded[gname] = rec
                else:
                    recorded[gname] = None

            for idx, gname in enumerate(glyph_order, start=1):
                rec = recorded[gname]
                adv_width, _ = hmtx[gname]
                if rec is None:
                    glyf[gname] = TTGlyphPen(None).glyph()
                    continue
                tt_pen, used_fallback = embolden_glyph_outline(rec, adv_width, cy, upm, spec.params)
                if used_fallback:
                    fallbacks += 1
                glyph = tt_pen.glyph()
                glyph.recalcBounds(glyf)
                glyf[gname] = glyph
                hmtx[gname] = (adv_width, glyph.xMin)

                if idx % 10000 == 0 or idx == len(glyph_order):
                    print(f"  Processed {idx}/{len(glyph_order)} glyphs ({time.perf_counter() - t0:.1f}s)")

        drop_hinting(font)
        spec.unhinted_path.parent.mkdir(parents=True, exist_ok=True)
        font.save(spec.unhinted_path)
        print(f"  Saved {spec.unhinted_path} in {time.perf_counter() - t0:.1f}s (fallbacks={fallbacks})")

    if ttfautohint_exe is not None:
        if skip_existing and spec.hinted_path.exists():
            print(f"  Skipping existing {spec.hinted_path}")
        else:
            th0 = time.perf_counter()
            run_ttfautohint(ttfautohint_exe, spec.unhinted_path, spec.hinted_path)
            print(f"  Hinted -> {spec.hinted_path} ({time.perf_counter() - th0:.1f}s)")

    return fallbacks


def verify_common_metadata(ttf_path: Path, spec: BuildSpec, expected_version: str | None) -> TTFont:
    """Verify unified vertical metrics, OS/2, head, and name table on one TTF."""
    out = TTFont(ttf_path)
    hhea = out["hhea"]
    os2 = out["OS/2"]
    head = out["head"]

    assert (hhea.ascent, hhea.descent, hhea.lineGap) == (UNIFIED_ASCENT, UNIFIED_DESCENT, UNIFIED_LINE_GAP)
    assert (os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap) == (
        UNIFIED_ASCENT,
        UNIFIED_DESCENT,
        UNIFIED_LINE_GAP,
    )
    assert (os2.usWinAscent, os2.usWinDescent) == (UNIFIED_WIN_ASCENT, UNIFIED_WIN_DESCENT)
    assert (os2.sxHeight, os2.sCapHeight) == (UNIFIED_X_HEIGHT, UNIFIED_CAP_HEIGHT)
    if "vhea" in out:
        vhea = out["vhea"]
        assert (vhea.ascent, vhea.descent, vhea.lineGap) == (UNIFIED_VHEA_ASCENT, UNIFIED_VHEA_DESCENT, 0)

    assert os2.usWeightClass == spec.weight_class
    if spec.weight_name == "Regular":
        assert (head.macStyle & 0x0001) == 0
        assert (os2.fsSelection & 0x0160) == 0x0140, f"Unexpected fsSelection: {hex(os2.fsSelection)}"
    elif spec.weight_name == "Bold":
        assert (head.macStyle & 0x0001) == 1
        assert (os2.fsSelection & 0x0160) == 0x0120, f"Unexpected fsSelection: {hex(os2.fsSelection)}"
    else:
        assert (head.macStyle & 0x0001) == 0
        assert (os2.fsSelection & 0x0160) == 0x0100, f"Unexpected fsSelection: {hex(os2.fsSelection)}"

    for r in out["name"].names:
        if r.nameID in MANAGED_NAME_IDS:
            txt = r.toUnicode()
            assert txt.startswith(FAMILY_BASE) or txt.startswith(PS_BASE) or txt == spec.weight_name, (
                f"Unexpected name record {r.nameID}: {txt!r}"
            )
    if expected_version is not None:
        v5 = out["name"].getName(5, 3, 1, 0x409)
        assert v5 is not None and v5.toUnicode() == f"Version {expected_version}", (
            f"{ttf_path} unexpected nameID 5: {v5.toUnicode() if v5 else None!r}"
        )
    return out


def verify_specs(specs: tuple[BuildSpec, ...], expect_hinted: bool, expected_version: str | None) -> None:
    """Verify both unhinted and hinted outputs for all selected specs."""
    print(f"\n=== Verifying {len(specs)} Variant(s) ===")
    for spec in specs:
        assert spec.unhinted_path.exists(), f"Missing unhinted output: {spec.unhinted_path}"
        unhinted = verify_common_metadata(spec.unhinted_path, spec, expected_version)
        for tag in HINTING_TABLES:
            assert tag not in unhinted, f"{spec.unhinted_path} unexpectedly contains {tag}"
        assert "gasp" in unhinted and unhinted["gasp"].gaspRange == {0xFFFF: 0x000F}, (
            f"{spec.unhinted_path} unexpected gasp: {unhinted['gasp'].gaspRange if 'gasp' in unhinted else None}"
        )
        assert (unhinted["head"].flags & (0x0004 | 0x0010)) == 0, (
            f"{spec.unhinted_path} unexpected head.flags: {hex(unhinted['head'].flags)}"
        )

        if spec.params is not None:
            glyf = unhinted["glyf"]
            composites = sum(1 for g in unhinted.getGlyphOrder() if glyf[g].isComposite())
            assert composites == 0, f"{spec.unhinted_path} has {composites} composites"

            orig = TTFont(spec.source_path)
            orig_gs = orig.getGlyphSet()
            out_gs = unhinted.getGlyphSet()
            cmap = unhinted.getBestCmap()
            for ch in SAMPLE_CHARS:
                gn = cmap[ord(ch)]
                ap_orig = AreaPen(orig_gs)
                orig_gs[gn].draw(ap_orig)
                ap_out = AreaPen(out_gs)
                bp_out = BoundsPen(out_gs)
                out_gs[gn].draw(ap_out)
                out_gs[gn].draw(bp_out)
                coords = glyf[gn].coordinates
                assert all(isinstance(x, int) and isinstance(y, int) for x, y in coords)
                assert ap_out.value < 0, f"{spec.unhinted_path} {ch} area={ap_out.value}"
                assert abs(ap_out.value) > abs(ap_orig.value), (
                    f"{spec.unhinted_path} {ch} did not gain ink: {ap_orig.value} -> {ap_out.value}"
                )

        hint_status = "skipped"
        if expect_hinted:
            assert spec.hinted_path.exists(), f"Missing hinted output: {spec.hinted_path}"
            hinted = verify_common_metadata(spec.hinted_path, spec, expected_version)
            for tag in HINTING_TABLES:
                assert tag in hinted, f"{spec.hinted_path} missing {tag}"
            hint_status = "hinted OK"

        n1 = unhinted["name"].getName(1, 3, 1, 0x409).toUnicode()
        os2 = unhinted["OS/2"]
        print(
            f"{spec.filename:<34} weight={os2.usWeightClass} fsSel={hex(os2.fsSelection)} "
            f"name1={n1!r} unhinted=OK ({hint_status})"
        )


def package_releases(specs: tuple[BuildSpec, ...], version: str | None, include_hinted: bool) -> None:
    """Create 6 regional zip archives (SC/TC/JP x unhinted/hinted) in dist/packages/."""
    PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
    ver_tag = version or "dev"
    regions = tuple(dict.fromkeys(s.region for s in specs))
    extra_docs = [p for p in (Path("LICENSE"), Path("README.md")) if p.exists()]

    print(f"\n=== Packaging Release Archives in {PACKAGES_DIR} ===")
    for region in regions:
        region_specs = [s for s in specs if s.region == region]
        editions = [("unhinted", [s.unhinted_path for s in region_specs])]
        if include_hinted:
            editions.append(("hinted", [s.hinted_path for s in region_specs]))

        for edition, font_paths in editions:
            zip_path = PACKAGES_DIR / f"{PS_BASE}-{region}-{edition}-v{ver_tag}.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fp in font_paths:
                    zf.write(fp, arcname=fp.name)
                for doc in extra_docs:
                    zf.write(doc, arcname=doc.name)
            print(f"  Created {zip_path} ({zip_path.stat().st_size:,} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Sins IPAex XiHei font variants.")
    parser.add_argument(
        "--only",
        nargs="+",
        help="Optional variant keys to build (e.g., SC-Bold TC-Regular). Defaults to all.",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Reuse existing unhinted/hinted outputs if already present.",
    )
    parser.add_argument(
        "--version",
        help="Release version to embed in head.fontRevision and nameID 5 (e.g., 1.0.0).",
    )
    parser.add_argument(
        "--package",
        action="store_true",
        help="Package fonts into 6 regional unhinted/hinted zip archives in dist/packages/.",
    )
    args = parser.parse_args()
    version = normalize_version(args.version) if args.version else None

    if args.only:
        wanted = set(args.only)
        specs = tuple(s for s in BUILD_SPECS if s.key in wanted)
        missing = wanted - {s.key for s in specs}
        if missing:
            raise SystemExit(f"Unknown --only key(s): {sorted(missing)}")
    else:
        specs = BUILD_SPECS

    ttfautohint_exe = find_ttfautohint()
    if ttfautohint_exe is None:
        print("Note: ttfautohint not found; only dist/unhinted/ will be generated.")
    else:
        print(f"Using ttfautohint: {ttfautohint_exe}")

    total_fallbacks = 0
    for spec in specs:
        total_fallbacks += build_one(spec, ttfautohint_exe, args.skip_existing, version)
    print(f"\nProcessed {len(specs)} variant(s) (total_fallbacks={total_fallbacks}).")
    verify_specs(specs, expect_hinted=ttfautohint_exe is not None, expected_version=version)
    if args.package:
        package_releases(specs, version, include_hinted=ttfautohint_exe is not None)


if __name__ == "__main__":
    main()
