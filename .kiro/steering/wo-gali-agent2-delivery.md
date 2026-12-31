---
inclusion: always
---

# WO GALI Agent 2: permanent delivery rule

This rule applies to every authorized change of Agent 2 (`agent_2_chatgpt_image_gen.py`): an upgrade, bug fix,
correction, revision, feature addition or version update. The owner set it in the V11.22 and V11.23 delivery orders.

1. Continue from the latest delivered source. Keep the filename `agent_2_chatgpt_image_gen.py`, its path in the
   repository root, the entry point and CLI compatibility, Brave CDP, duplicate-submission protection, crash recovery
   and every earlier safeguard.
2. Before delivery, run on the exact final bytes: `python -m py_compile`, pyflakes, `node --check` of the embedded
   page scripts, the full regression suite and the available production dry runs (with Pillow and with the standard
   library only). Never reuse results from before the last code change. Record the SHA-256 of the tested file.
3. Commit and push the final file to this repository's designated branch (`main` unless the owner names another).
   Never force-push, never change the repository visibility, and never commit credentials, browser profiles, session
   data, temporary test fixtures or unrelated files.
4. Verify the remote: the commit is on the branch, and the SHA-256 of the file read back through the GitHub API and
   through raw.githubusercontent.com (branch and commit) equals the tested local SHA-256.
5. The final response gives clickable links to the GitHub file page, the direct RAW download, the commit and any
   required supporting file, plus the commit SHA and the file SHA-256, the installation steps with exact PowerShell
   commands for `C:\AI KHAN\FINAL NEW BEST STORY\WO_GALI_AUTOMATION`, and an honest list of what could not be
   validated (Windows, Brave, live ChatGPT, real reference assets).
6. A local path, a progress update, an implementation summary or a test report alone is not a delivery. If GitHub
   authentication or permissions block the push, name the exact blocker and provide the file through another
   available download mechanism.
