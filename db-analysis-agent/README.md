# DB Analyst

Standalone, read-only MySQL 5.7 discovery and modernisation analysis. No source files, table list, schema description or application access are needed. See [prerequisites](PREREQUISITES.md) before connecting.

## Run

From the release root, configure [db-analysis.json](../release-template/config/db-analysis.json) once. Set `ai.endpoint`, `ai.model`, `ai.api_style` (`deployments`, `v1` or `base_url`), `ai.api_version` for classic deployments, `ai.auth_header` (`api-key`, `Ocp-Apim-Subscription-Key`, or `Authorization` for bearer), and optional non-secret `ai.headers`. `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_DEPLOYMENT` override the template. Paths are relative to the config. Leave `mysql_ca_file` empty for system trust or set it to a PEM CA chain. Never put credentials in JSON.

```powershell
$env:AZURE_OPENAI_API_KEY = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'APIM key'))).Password
.\db-analyst\db-analyst.exe check --config config\db-analysis.json
.\db-analyst\db-analyst.exe run --config config\db-analysis.json
```

Paste the connection string at the **hidden prompt** each time. Alternatively, in a dedicated PowerShell session:

```powershell
$env:DB_CONNECTION_STRING = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'MySQL connection string'))).Password
```

Accepted examples (placeholders only):

```text
mysql://reader:URL_ENCODED_PASSWORD@db.example.internal:3306/books
jdbc:mysql://db.example.internal:3306/books?user=reader&password=URL_ENCODED_PASSWORD&sslMode=VERIFY_IDENTITY
Server=db.example.internal;Port=3306;Database=books;Uid=reader;Pwd="PASSWORD";SslMode=VerifyFull;
```

Use percent encoding for URI credentials (`%2B` for a literal plus in a query). Quote Windows values containing semicolons and double embedded matching quotes. Default port 3306. Omit `/books` or `Database=books;` to discover **all visible application schemas**; `mysql`, `sys`, `information_schema`, `performance_schema` and `ndbinfo` are excluded. A named database never falls back to discovery. An out-of-scope parent can be named in local FK metadata but is not queried. No arbitrary driver options: remove unrelated JDBC parameters. TLS options can never lower verification.

`check` verifies TLS, read-only mode, table visibility and a real structured model response using synthetic evidence. `READY` is not proof of complete catalog visibility. `run` uses fixed catalog reads in a server-enforced read-only transaction and rolls back and disconnects **before** any AI calls. No runtime SQL input, stored routine execution, or model tools. SQL bodies are analysed in memory for keyword signals only; definitions, literal defaults, comments and grants are not exported.

### Optional profiling

Only after approval, add `--profile` to `run`. Across all schemas the first 50 eligible InnoDB base tables in catalog order get one aggregate query each (5-second MySQL execution-time hint, 35-second socket read timeout). No views. Per table: at most 20 non-generated scalar columns up to 1,024 declared text bytes, excluding sensitive-name matches; at most 1,000 unordered rows in the derived sample. Only sample size, NULL counts and distinct non-null counts return to the client. This limits sample size, not physical I/O. Skips and permission/time-limit gaps are reported. No individual values, min/max values or samples are saved or sent to AI.

### Reports and AI boundary

Each successful run creates a UTC subdirectory under `output_dir` with **report.html**, **report.md** and **analysis.json**. Start with the HTML findings, then trace IDs to columns, indexes, composite relationships, estimated sizes, visible database logic and optional profiles. `S1T2` is table/view 2 in schema 1; `S1L3` is stored object 3. Visibility and signals are not proof of completeness or behaviour.

The required AI review uses batches of up to 30 objects. Only generated IDs, fixed-vocabulary domain hints and SQL keyword signals, structural flags, type/count summaries, catalog estimates and dependency IDs (first 20 parents per table) go to the configured endpoint. No original object names, host, connection string, SQL text or profile counts. Prioritised reviews cite IDs from that batch. Validate AI hypotheses with application owners. Model failure, truncation, missing configuration or invalid references fail the run without publishing a successful report. HTTP 429 and transient service errors get up to two retries.

For MySQL 1045/1044 check account and schema access; 2003/2026 check network, TLS version, CA and hostname. For HTTP 401/403 check the APIM header/key and quota; 404 check routing; 400 check structured outputs. Close the console and revoke temporary access after use.

## Build or install from source

From this package directory: `.\build_exe.ps1` produces `dist\db-analyst\` (copy the **whole folder** and the config), or `.\install.ps1` creates `.venv`. Both accept `-Python C:\Python312\python.exe`. The installer accepts `-IndexUrl` or `-Wheelhouse`. For Python use `.\.venv\Scripts\db-analyst.exe check --config ..\release-template\config\db-analysis.json`. Run tests with `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` on Python 3.12. The parent [release build](../build-release.ps1) includes the executable and template.
