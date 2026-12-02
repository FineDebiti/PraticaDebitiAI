"""Risoluzione portabile dei font TTF UTF-8 (Windows / macOS / Linux) per i PDF Fase 5."""

from __future__ import annotations

from pathlib import Path
from fpdf import FPDF

ASSETS_FONTS_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"

REQUIRED_FONT_FILES = {
    "sans_regular": ASSETS_FONTS_DIR / "DejaVuSans.ttf",
    "sans_bold": ASSETS_FONTS_DIR / "DejaVuSans-Bold.ttf",
    "mono_regular": ASSETS_FONTS_DIR / "DejaVuSansMono.ttf",
}


def get_bundled_font_paths() -> dict[str, Path]:
    """Restituisce i percorsi assoluti dei font bundled nel repository."""
    for label, path in REQUIRED_FONT_FILES.items():
        if not path.is_file():
            raise FileNotFoundError(
                f"Font UTF-8 obbligatorio mancante ({label}): {path}"
            )
    return dict(REQUIRED_FONT_FILES)


def register_fase5_fonts(pdf: FPDF) -> tuple[str, str]:
    """Registra i font DejaVu UTF-8 bundled sull'istanza FPDF senza percorsi di sistema hardcoded."""
    fonts = get_bundled_font_paths()
    pdf.add_font("DejaVu", "", str(fonts["sans_regular"]))
    pdf.add_font("DejaVu", "B", str(fonts["sans_bold"]))
    pdf.add_font("DejaVuMono", "", str(fonts["mono_regular"]))
    return "DejaVu", "DejaVuMono"
