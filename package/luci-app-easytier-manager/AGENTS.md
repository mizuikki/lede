# EasyTier Manager LuCI translations

- Follow the global LuCI language preference. Keep English as the fallback. Do not add a page-specific language switch, browser language storage or inline bilingual dictionaries.
- Use extractable English literals in `_()` for labels, actions, confirmations, status, diagnostics, privacy notices and errors. Keep menu titles in English and include them in the catalog. Translate complete sentences with matching placeholders. Keep user data separate from translation keys and render it as text.
- Map backend codes through `errorMessages` and `readinessText`. Use a translated generic fallback for unknown codes. Do not parse English messages or display raw backend exceptions.
- Update `po/templates/easytier-manager.pot` and `po/zh_Hans/easytier-manager.po` together. Keep all Simplified Chinese entries translated. Preserve the standard LuCI package layout and the default profile's `luci-i18n-easytier-manager-zh-cn` dependency selection.
- For catalog edits, run the shared test in the root guide and `msgfmt --check --statistics -o /dev/null package/luci-app-easytier-manager/po/zh_Hans/easytier-manager.po` from the repository root. For changes to language handling, verify the affected UI in English and Simplified Chinese and check English fallback without the app catalog in an isolated test environment.
