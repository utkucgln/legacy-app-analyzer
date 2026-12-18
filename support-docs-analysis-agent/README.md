# Support Docs Analyst

Turn business requirements, operating procedures, manuals and other support documents into an evidence register, coverage assessment and modernisation review. Supply one document or a directory. No fixed template, product name, section numbering or database access is required. See [prerequisites](PREREQUISITES.md).

## Run on Windows

Extract the whole package. From the release root:

```powershell
.\docs-analyst\docs-analyst.exe preview "D:\approved-documents"
```

**Preview is local.** It requires no model or API key. Open the report, check the inventory, and inspect `preview_batches` in `analysis.json` for the exact evidence eligible for model review. If sensitive text remains, redact a working copy and repeat. Run against the same unchanged, approved input. `run` reads documents again, not the preview.

Configure `config\docs-analysis.json` with the approved Azure OpenAI/APIM `ai.endpoint` and `ai.model`. Choose `api_style` (`deployments`, `v1` or `base_url`), `api_version` for classic deployments, `auth_header` (`api-key`, `Ocp-Apim-Subscription-Key` or `Authorization` for bearer) and optional non-secret `headers`. `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_DEPLOYMENT` override the file. Never store a key in the configuration.

```powershell
$env:AZURE_OPENAI_API_KEY = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'APIM key'))).Password
.\docs-analyst\docs-analyst.exe check "D:\approved-documents"
.\docs-analyst\docs-analyst.exe run   "D:\approved-documents"
```

Replace the directory with a single file if desired. `--config <file>` overrides the packaged template. Relative output paths resolve against its folder. Without a config the default is `docs-analysis-out` in the current directory, outside the input tree.

`check` parses the input locally and makes a real model request with synthetic evidence only. `READY` does not certify document coverage. `run` requires successful structured AI review of all eligible batches, up to 60 items or about 18,000 characters per batch. Invalid references, truncation and failed calls stop the run; no simulated AI review is substituted. For 401/403 check the header, subscription key and quota; for 404 check the endpoint style; for 400 check model capabilities.

## Review the results

Each successful `preview` or `run` creates a separate UTC folder under `work\docs-analysis-out`:

| Output | Purpose |
|---|---|
| `report.html` | Navigable assessment. Select evidence IDs to jump from recommendations and findings to the source register. |
| `traceability.xlsx` | Filterable requirements, functional areas, criteria, scenario links, roles, rules, workflows, features, decisions and review actions. Text is written as literal values, not spreadsheet formulas. |
| `report.md` | Shareable text view, subject to customer approval. |
| `analysis.json` | Source inventory, document and evidence IDs, local locations, structured findings, links and model reviews (or outbound evidence preview). |

`D` IDs identify local documents; `E` IDs identify individual evidence blocks within one run. Resolve each row to a Word paragraph or table row, PDF page and extracted line, or text line. The original reference is preserved where recognised. Duplicate IDs with different wording are possible conflicts, not adjudicated decisions. Unresolved references, TBDs, missing criteria and open decisions need business-owner review.

Explicit criteria, linked scenarios and unverified suggestions are separate. Links use recognised reference codes or an immediately following acceptance clause. Candidates use at least two shared content words within one document, up to two suggestions per requirement. They never establish coverage. No extracted criterion proves that a test was executed or passed. AI recommendations are batch-local hypotheses; reconcile them across document versions.

## Scope and privacy

- Reads DOCX body paragraphs and top-level tables, selectable-text PDF pages, UTF-8 or BOM-marked UTF-16 TXT and Markdown (`.md`, `.markdown`). Headings, table labels, requirement identifiers and obligation phrases are heuristics. Complex layouts, wrapped PDF lines and custom templates may need cleanup. No OCR, image analysis, macros, linked-content fetching, legacy `.doc` files, comments or tracked-change reconciliation.
- Recurses through directories without following directory links or junctions. Skips Office lock files, unreadable inputs and exact byte duplicates. Inspect document statuses and warnings. Limits: 50 MiB per file, 150 MiB expanded DOCX, 20,000 body blocks and 2 million characters per collection. Split oversized paragraphs or collections before retrying.
- Only sanitised excerpts, section labels, inferred types and generated evidence IDs/links are passed to the configured model. No original files, source paths, local locations or document inventory are attached. Common credential assignments, email addresses, long numbers, URLs and paths are masked; recognised control and sign-off rows are withheld. This is not comprehensive PII detection. Names and business-sensitive content can remain. Review the preview and obtain approval first.
- Store all results as confidential, close the PowerShell session and apply the agreed retention policy.

## Source install and build

Keep the sibling `db-analysis-agent` folder: it supplies the existing direct AI client only. Use `.\install.ps1` or `.\build_exe.ps1` with Python 3.12 x64 (`-Python C:\Python312\python.exe` if needed). The build creates `dist\docs-analyst`; distribute the entire folder plus `config\docs-analysis.json`. The parent toolkit build includes both automatically.

```powershell
.\.venv\Scripts\docs-analyst.exe preview "D:\approved-documents" --config ..\release-template\config\docs-analysis.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
