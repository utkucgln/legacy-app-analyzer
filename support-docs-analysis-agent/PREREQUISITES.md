# Support Docs Analyst prerequisites

- Windows x64 operator machine. Windows Server 2012 R2 with KB2999226 and current certificate roots is a target; validate the actual host with `preview` and `check`. No Python, Office, Word automation, database, browser or administrator privileges are required for the executable.
- Read-only access to a stable, authorised copy of the input. Convert legacy formats and scanned pages to supported text formats separately. The output directory must be writable, access-controlled and outside the input tree.
- `preview` works offline. For `check` and `run`, provide approved HTTPS access to an existing Azure OpenAI/APIM Chat Completions deployment with strict JSON-schema output, a trusted certificate chain, available quota and the process-only `AZURE_OPENAI_API_KEY`. Obtain approval for sending sanitised business text before `run`.
- Build only: Python 3.12 x64 on Windows with the sibling DB Analyst source folder and access to a Python package mirror or PyPI. For offline source installation use `pip download ..\db-analysis-agent . setuptools wheel -d D:\wheels` on a matching machine, then `.\install.ps1 -Wheelhouse D:\wheels`.
