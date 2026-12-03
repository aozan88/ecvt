"""G6: the leak check finds personal data, an institution's data and code, and lets the
repository through as it is. The sample values are built at run time, so this file is
not a finding of its own. Offline, $0."""

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import privacy_check as pc

CONFIG = yaml.safe_load((ROOT / "gates" / "privacy.yaml").read_text(encoding="utf-8"))


def _tckn(nine="123456789"):
    d = [int(c) for c in nine]
    d10 = (sum(d[0::2]) * 7 - sum(d[1::2])) % 10
    return nine + str(d10) + str((sum(d) + d10) % 10)


def _iban(bban="0006100519786457841326"):
    check = 98 - int("".join(str(int(c, 36)) for c in bban + "TR00")) % 97
    return f"TR{check:02d}{bban}"


def _card(fifteen="453201511283036"):
    for last in "0123456789":
        if pc.luhn_valid(fifteen + last):
            n = fifteen + last
            return " ".join(n[i : i + 4] for i in range(0, 16, 4))


def _rules(text, terms=()):
    return [f.rule for f in pc.scan_text("x.md", text, CONFIG, list(terms))]


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("mail " + "ali.veli" + "@" + "kurum.gov.tr", "email"),
        ("TCKN " + _tckn(), "tckn"),
        ("IBAN " + _iban(), "iban"),
        ("tel " + "05" + "32 123 45 67", "phone"),
        ("card " + _card(), "card"),
        ("db at 10." + "20.30.40", "private_ip"),
        ("host api.kurum." + "internal", "internal_host"),
        ("HİZMETE" + " ÖZEL belge", "marking"),
        ("Copyright" + " (c) 2019 Kurum A.Ş.", "copyright"),
    ],
)
def test_each_rule_finds_its_leak(text, rule):
    assert rule in _rules(text)


@pytest.mark.parametrize(
    "text",
    [
        "docs at " + "a" + "@example.com and admin" + "@ecvt.local",
        "sha 9f8e7d6c5b4a31234567890ab and id 12345678901ab",  # inside a hash or id
        "TCKN-like " + _tckn()[:10] + "9",  # bad checksum
        "IBAN-like TR00" + "0006100519786457841326",  # bad mod-97
        "version 10.2.3 and 127.0.0.1",
        "the confidentiality of balances; settings in ecvt-settings.local.yaml, .env.local",
        "host.docker" + ".internal is Docker's",
    ],
)
def test_what_is_not_a_leak(text):
    assert _rules(text) == []


def test_a_private_term_is_reported_by_number_never_by_its_text():
    found = pc.scan_text("r.json", '{"system": "Acme Bordro"}', CONFIG, ["acme bordro", "zz"])
    assert [(f.rule, f.detail) for f in found] == [("private_term", "term #1")]
    assert "acme" not in str(found[0]).lower()
    assert pc.private_terms("acme bordro, x,\nKurum A") == [
        "acme bordro",
        "Kurum A",
    ]  # < 3 chars dropped


def test_a_finding_shows_only_a_masked_value():
    (found,) = pc.scan_text("x", "TCKN " + _tckn(), CONFIG, [])
    assert _tckn() not in str(found) and "…" in found.detail


def test_an_institution_plugin_stays_a_stub(tmp_path):
    (tmp_path / "plugins" / "ikys").mkdir(parents=True)
    stub = tmp_path / "plugins" / "ikys" / "__init__.py"
    stub.write_text('"""stub"""\n')
    assert pc.check_plugins(tmp_path, CONFIG) == []
    (tmp_path / "plugins" / "ikys" / "models.py").write_text("class Employee: ...\n")
    assert [f.rule for f in pc.check_plugins(tmp_path, CONFIG)] == ["private_plugin"]
    (tmp_path / "plugins" / "ikys" / "models.py").unlink()
    stub.write_text("x = 1\n" * 100)
    assert "bytes" in pc.check_plugins(tmp_path, CONFIG)[0].detail


def test_scan_reads_a_folder_outside_git_and_honours_the_allow_list(tmp_path):
    (tmp_path / "LICENSE").write_text("Copyright" + " (c) 2026 someone\n")
    (tmp_path / "report.md").write_text("owner: " + "ayse" + "@" + "kurum.com.tr\n")
    (tmp_path / "blob.bin").write_bytes(b"\0" + b"0532" + b"1234567")
    found, read = pc.scan(
        list(tmp_path.iterdir()), tmp_path, config={**CONFIG, "private_plugins": {}}, terms=[]
    )
    assert read == 2 and [(f.path, f.rule) for f in found] == [("report.md", "email")]


def test_the_repository_is_clean():
    """Gate G6's leak item, offline: the tracked tree, landing/ (published reports and
    the Domain Map) included. Private terms are checked where they are set (CI, .env)."""
    found, read = pc.scan(pc.tracked_files(), terms=[])
    assert read > 300 and found == [], "\n".join(map(str, found))


def test_a_private_term_in_a_file_name_is_found(tmp_path):
    (tmp_path / "acme-payroll.md").write_text("nothing here\n")
    found, _ = pc.scan(
        list(tmp_path.iterdir()), tmp_path, config={**CONFIG, "private_plugins": {}}, terms=["acme"]
    )
    assert [(f.rule, f.detail) for f in found] == [("private_term", "term #1 in the file's path")]
