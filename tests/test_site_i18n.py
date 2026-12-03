"""The Turkish pages say what the English ones say: same figures, every string translated."""

import re
from pathlib import Path

LANDING = Path(__file__).resolve().parents[1] / "landing"


def _stats(path: Path) -> list[list[str]]:
    blocks = re.findall(r'<div class="stat"><b>(.*?)</b>', path.read_text())
    return [sorted(re.findall(r"\d+", b)) for b in blocks]


def test_landing_figures_match_across_languages():
    en, tr = _stats(LANDING / "index.html"), _stats(LANDING / "tr" / "index.html")
    assert en and en == tr


def test_landing_pages_link_each_other():
    assert 'href="tr/"' in (LANDING / "index.html").read_text()
    assert 'href="../"' in (LANDING / "tr" / "index.html").read_text()


def _table(html: str, lang: str) -> set[str]:
    block = re.search(rf"\n  {lang}: \{{\n(.*?)\n  \}},", html, re.DOTALL).group(1)
    return set(re.findall(r'"([\w.\- ]+)":', block))


def test_explorer_turkish_covers_every_string():
    html = (LANDING / "explorer" / "index.html").read_text()
    en, tr = _table(html, "en"), _table(html, "tr")
    static = set(re.findall(r'data-i18n="([\w.]+)"', html)) | set(re.findall(r'data-i18n-aria="([\w.]+)"', html))
    assert en - tr == set()
    assert static - tr == set()
