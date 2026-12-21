"""Static contracts for the EasyTier Manager's native LuCI translations."""

from __future__ import annotations

import ast
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "package/luci-app-easytier-manager"
VIEW = APP / "htdocs/luci-static/resources/view/easytier-manager/overview.js"
UCODE = ROOT / "package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager"
TOMLCHECK = ROOT / "package/easytier-manager/src/tomlcheck.c"
POT = APP / "po/templates/easytier-manager.pot"
PO = APP / "po/zh_Hans/easytier-manager.po"


def po_entries(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    field = None
    values: dict[str, str] = {}

    def save() -> None:
        nonlocal values
        if "msgid" in values:
            entries[values["msgid"]] = values.get("msgstr", "")
        values = {}

    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r'^(msgid|msgstr)\s+(".*")$', line)
        if match:
            if match.group(1) == "msgid" and values:
                save()
            field = match.group(1)
            values[field] = ast.literal_eval(match.group(2))
            continue
        if line.startswith('"') and field:
            values[field] += ast.literal_eval(line)
        elif not line.strip():
            field = None
    save()
    return entries


class EasyTierManagerI18nTests(unittest.TestCase):
    def test_pot_and_simplified_chinese_catalogs_match_and_are_translated(self):
        template = po_entries(POT)
        translated = po_entries(PO)
        template_ids = set(template) - {""}
        translated_ids = set(translated) - {""}
        self.assertEqual(template_ids, translated_ids)
        missing = sorted(msgid for msgid in template_ids if not translated[msgid].strip())
        self.assertEqual(missing, [])
        self.assertIn('"Language: zh_Hans\\n"', PO.read_text(encoding="utf-8"))

        view = VIEW.read_text(encoding="utf-8")
        literals = set()
        for match in re.finditer(r"_\(\s*('(?:\\.|[^'\\])*')\s*\)", view):
            literals.add(ast.literal_eval(match.group(1)))
        self.assertEqual(sorted(literals - template_ids), [])

    def test_frontend_covers_every_backend_error_code(self):
        ucode = UCODE.read_text(encoding="utf-8")
        tomlcheck = TOMLCHECK.read_text(encoding="utf-8")
        view = VIEW.read_text(encoding="utf-8")
        backend_codes = set(re.findall(r"\bfailure\('([a-z0-9_]+)'", ucode))
        backend_codes.update(re.findall(r'"code":"([a-z0-9_]+)"', tomlcheck))
        backend_codes.add("diagnostic_query_failed")
        block = re.search(r"const errorMessages = \{(.*?)\n\t\t\};", view, re.S)
        self.assertIsNotNone(block)
        frontend_codes = re.findall(r"^\s*([a-z0-9_]+): _\(", block.group(1), re.M)
        self.assertEqual(len(frontend_codes), len(set(frontend_codes)), "duplicate error code mapping")
        self.assertEqual(backend_codes - set(frontend_codes), set())
        readiness_codes = set(re.findall(
            r"(?:identity_failure\(state, |reason_code = |readiness_code = )'([a-z0-9_]+)'", ucode))
        readiness_block = re.search(r"function readinessText\(code\) \{(.*?)\n\t\t\}", view, re.S)
        self.assertIsNotNone(readiness_block)
        readiness_messages = set(re.findall(r"^\s*([a-z0-9_]+): _\(", readiness_block.group(1), re.M))
        self.assertEqual(readiness_codes - readiness_messages, set())
        self.assertIn("The operation failed. No further information is available.", view)
        self.assertNotIn("result.error", view)
        self.assertNotIn("sessionStorage", view)

    def test_backend_failures_have_stable_code_error_and_details_shapes(self):
        ucode = UCODE.read_text(encoding="utf-8")
        tomlcheck = TOMLCHECK.read_text(encoding="utf-8")
        self.assertRegex(ucode, r"let result = \{ ok: false, code: code, error: error, details: \{\} \}")
        self.assertIn("details: { query: name }", ucode)
        for code in re.findall(r'"code":"([a-z0-9_]+)"', tomlcheck):
            self.assertRegex(tomlcheck, rf'"code":"{re.escape(code)}","error":"[^"]+","details":\{{')
        self.assertNotRegex(ucode, r"\berror:\s*e(?:rror)?\.message")

    def test_app_uses_luci_package_layout_and_profile_installs_translation(self):
        makefile = (APP / "Makefile").read_text(encoding="utf-8")
        contract = (ROOT / ".github/fork-contract.yml").read_text(encoding="utf-8")
        profile = (ROOT / "profiles/x86_64-passwall-docker.diffconfig").read_text(encoding="utf-8")
        self.assertIn("include $(TOPDIR)/feeds/luci/luci.mk", makefile)
        self.assertTrue((APP / "htdocs/luci-static/resources/view/easytier-manager/overview.js").is_file())
        self.assertTrue((APP / "root/usr/share/luci/menu.d/luci-app-easytier-manager.json").is_file())
        self.assertIn("CONFIG_PACKAGE_luci-i18n-easytier-manager-zh-cn=y", profile)
        self.assertIn("luci-i18n-easytier-manager-zh-cn", contract)


if __name__ == "__main__":
    unittest.main()
