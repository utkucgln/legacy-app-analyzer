# Application Log Analyst prerequisites

- **Machine:** Windows x64 analysis VM or application server. Windows Server 2012 R2 with KB2999226 and current certificate roots is a target; validate the actual machine with `check`. The executable distribution requires neither Python, a browser, Node.js, Java nor database access.
- **Input:** read-only access to an approved application log directory, preferably a stable copy including relevant rotations. Do not point the tool at an entire drive, user profile or unrelated documents. It samples candidate file contents, not only `.log` files. Active files may change during a scan.
- **Output:** a separate writable directory restricted to the authorised team. Apply the customer's retention policy to snapshots and reports.
- **AI:** approved HTTPS access to the existing Azure OpenAI/APIM Chat Completions deployment with strict JSON-schema output. Trust the gateway CA. Use `AZURE_OPENAI_API_KEY` in the current process only. Obtain approval for aggregate evidence before running. No cloud provisioning or GitHub login required.
- **Build only:** Windows, Python 3.12 x64, the sibling DB Analyst source package for its AI client, and a Python package mirror or PyPI. For offline source installation, prepare `pip download ..\db-analysis-agent . setuptools wheel -d D:\wheels`, then use `.\install.ps1 -Wheelhouse D:\wheels` with both source folders.
