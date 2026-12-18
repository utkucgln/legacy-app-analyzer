# Application Log Analyst

Give the analyst a single directory. It discovers logs recursively, groups recurring operational issues and builds a runtime picture for modernisation. No fixed directory names, application configuration, live database or application access are required. See [prerequisites](PREREQUISITES.md).

## Windows quick start

Extract the whole ZIP. In `config\log-analysis.json` set `ai.endpoint` and `ai.model` to the approved Azure OpenAI/APIM endpoint and deployment. Select `api_style` (`deployments`, `v1` or `base_url`), `api_version` for classic deployments, `auth_header` (`api-key`, `Ocp-Apim-Subscription-Key` or `Authorization` for bearer), and optional non-secret `headers`. `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_DEPLOYMENT` override the file. Do not put the key in JSON.

```powershell
$env:AZURE_OPENAI_API_KEY = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'APIM key'))).Password
.\log-analyst\log-analyst.exe check "D:\TFC11\logs"
.\log-analyst\log-analyst.exe run   "D:\TFC11\logs"
```

Replace the example path with any approved log tree. `--config <file>` overrides the packaged template. `output_dir` is relative to the config and must be **outside** the input tree. With no template, set the three environment variables and run from outside the log tree; output defaults to `log-analysis-out` under the current directory.

`check` scans locally, reports coverage counts and tests the required model with synthetic evidence only. It writes no reports. `READY` does not imply all files were recognised. `run` rescans, requests one structured review and prints the report location. HTTP 429 and transient service errors get up to two retries. A model failure or invalid evidence reference exits nonzero without publishing a successful assessment.

## What is covered

- Nested folders including backups, rotated logs, gzip streams and files inside ZIPs. ZIP members are read in memory in chunks, not extracted. No nested archive expansion. Directory links, junctions, file links, encrypted members and unsupported inputs are skipped. Exact SHA-256 matches of decompressed bytes count once. Overlapping files, reformatted copies and different encodings are **not** deduplicated by event.
- Recognition by common file names and content signatures (first 100 lines within the first 64 KiB for unfamiliar names). UTF-8 and BOM-marked UTF-16. Invalid characters are counted. Log4j-style text, Java exception chains, common Tomcat records, JSON lines with level/severity or timestamp and message, and common HTTP access records. Unrecognised lines are counted rather than treated as successful activity.
- Daily severity timeline, recurring issues, exception causes, HTTP route/status activity, labelled millisecond timings, operational and application signals. Jobs, payments, sync, identity, external calls, database use, retries and capacity issues are keyword hypotheses, not confirmed workflows. Slow means at least 10,000 ms. No inference from unlabelled access-log timing fields.
- Safety limits per run: 512 MiB per uncompressed source, 8 GiB total stream read budget, 20,000 source records and 65,536 characters per line. Over-limit files are omitted, not counted partially. Further patterns after 5,000 are combined by severity. Check the report for limits, duplicate references and skipped files. Split large collections into smaller snapshots when necessary.

## Reports and data boundary

Open `work\log-analysis-out\<UTC run>\report.html` or `report.md`; use `analysis.json` for integration. `TOTAL` refers to recognised events. `P` identifiers link AI recommendations to local patterns, observed times, masked examples and a relative file/line reference (`archive.zip!member:line` for ZIPs). Only a small diagnostic vocabulary survives message masking. Names of files, components, exception types and normalised route paths remain local **and may be sensitive**. Review before sharing. Missing activity is not proof of unused functionality.

Only aggregate counts, predefined levels, format categories, signal tags, HTTP status counts, timing summaries and generated IDs are eligible for AI. The model gets totals plus up to 20 priority issues and 10 frequent activity patterns. No log lines, message examples, file paths, class names, URLs, time stamps or user-supplied identifiers are sent. Validate the AI's recommendations with operators and application owners.

If no events are found, check access and supported signatures. For 401/403 check APIM credentials and quota, for 404 the URL style, and for 400 structured output support. Close the PowerShell window after use.

## Source installation and build

Keep the sibling `db-analysis-agent` source folder alongside this package. The installer uses its existing direct AI client, not the database collector. On Windows with Python 3.12 x64, run `.\install.ps1` or `.\build_exe.ps1` (both accept `-Python C:\Python312\python.exe`). The latter creates `dist\log-analyst`; copy the entire folder and `..\release-template\config\log-analysis.json` into the release layout. The toolkit build does this automatically.

```powershell
.\.venv\Scripts\log-analyst.exe check "D:\logs" --config ..\release-template\config\log-analysis.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
