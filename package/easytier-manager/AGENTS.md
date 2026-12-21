# EasyTier Manager backend

- Keep rpcd, the TOML checker, service scripts and recovery tools independent of the UI language. Write errors, logs and configuration examples in English.
- Use the existing failure helper in ucode and the same JSON shape in the checker. Return `ok: false`, a stable lower_snake_case `code`, an English `error` and a `details` object. Keep existing codes stable when editing prose.
- Return only the fields needed to explain a failure. Exclude credentials, raw configuration, exception dumps and unsanitized subprocess output from diagnostics and logs.
- When adding an error or readiness code, update the corresponding LuCI mapping, POT, Simplified Chinese PO and tests in the same change. Exercise the failure path and verify the code and safe details independently of the wording.
