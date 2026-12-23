# EasyTier development language

These instructions apply to first-party EasyTier work across this repository, including the manager, LuCI app, Core packaging, related examples in `et-route-a`, build integration, tests and documentation. Leave unrelated packages and upstream sources in their existing languages.

- Write identifiers, comments, logs, diagnostics, package metadata, configuration templates, sample labels, test descriptions and technical documentation in English. Use English for commit messages and pull requests.
- Keep the repository's Chinese README entry and English README in their respective languages. Maintain `doc/easytier-manager.md` in English. Local planning and acceptance reports may be in Chinese.
- Use English source strings and LuCI translation catalogs for the user interface. Keep Simplified Chinese translations in the app's `po/zh_Hans/` directory. Preserve user-provided text in any language, including network labels and TOML comments.
- Use localized literals in tests only when exercising translated output or multilingual input. Assert stable error codes in API tests. Keep test logic and failure explanations in English.
- For changes spanning the UI and backend, read both package guides in `package/easytier-manager/AGENTS.md` and `package/luci-app-easytier-manager/AGENTS.md`. Run the relevant checks from the repository root. The shared localization contract test is `python3 -B -m unittest discover -s scripts/tests -p 'test_easytier_manager_i18n.py'`.
