# Handover guide: analysing your legacy application with the modernisation toolkit

> **Disclaimer:** this toolkit must not be used directly in production. Your internal security teams must review it before use. It was developed for Microsoft services only. See [DISCLAIMER.md](DISCLAIMER.md).

This guide takes you from receiving the toolkit to reviewing the analysis of your own application. Follow the phases in order. Each phase ends with a checkpoint; do not continue until it passes.

| Phase | What happens | Who | Typical duration |
|---|---|---|---|
| [0. Prepare](#phase-0-prepare) | Collect information, approvals and accounts | Project lead, APIM team, server admin, security | 1–5 days (mostly waiting for approvals) |
| [1. Build and install](#phase-1-build-transfer-and-verify) | Build the executables on a connected machine, transfer, verify and extract | Operator (build machine with internet) | 1 h |
| [2. Connect to Azure OpenAI](#phase-2-connect-to-azure-openai-through-api-management) | Configure and test the model access through APIM | Operator + APIM team | 30 min |
| [3. Legacy Decompiler](#phase-3-legacy-decompiler) | Extract evidence and reconstruct source from the deployed archive | Operator | 15 min – 2 h |
| [4. Source Code Analysis Agents](#phase-4-source-code-analysis-agents) | AI analysis of the code: architecture, rules, findings, migration plan | Operator | 1 h – 2 days (depends on size and quota) |
| [5. AI UI Analyst](#phase-5-ai-ui-analyst) | AI exploration of the user interface per role; UI design analysis | Operator + application owner | 1–8 h per run |
| [5B. DB Analyst](#phase-5b-db-analyst) | Independent read-only MySQL analysis | Operator + DBA | Depends on catalog size and quota |
| [5C. Application Log Analyst](#phase-5c-application-log-analyst) | Independent log discovery and runtime assessment | Operator + application owner | Depends on log volume |
| [5D. Support Docs Analyst](#phase-5d-support-docs-analyst) | Requirements, evidence and traceability | Operator + business owner | Depends on document volume |
| [6. Review results](#phase-6-review-the-results) | Read the reports, validate findings with the application experts | Architects, application owner | as needed |
| [7. Close down](#phase-7-close-down) | Rotate the key, archive or delete outputs | Operator, security | 30 min |

Conventions:
- `D:\modernisation` is the installation folder used in all examples. Any folder works; keep the path short.
- Commands are PowerShell, run from `D:\modernisation` unless stated otherwise.
- `<…>` marks a value you must replace.

---

## The toolkit in one page

Six tools run on Windows x64. On a **Windows Server 2012 R2** application server, use the Decompiler, UI, DB, Log and Support Docs Analysts there and run the Code Analyst on a newer machine (see 0.1.1):

| Tool | Input | Output | Uses AI | Network |
|---|---|---|---|---|
| **Legacy Decompiler** (`legacy-decompiler.exe`) | A copy of the deployed WAR/EAR | Reconstructed Java source from three decompilers with fidelity scores; inventory, configuration (secrets masked), SQL, integrations, entry points, Struts actions, validation rules, ORM mapping, dead code | No | None (fully offline) |
| **Source Code Analysis Agents** (`code-analyst.exe`) | Decompiler output, and/or the original source when available | Modernisation report: architecture, per-component assessment and strategy, verified business rules, security/reliability findings with CWE ids, target architecture and migration waves | Yes | Azure OpenAI / APIM endpoint only |
| **AI UI Analyst** (`ui-analyst.exe`) | The UAT URL and one test account per role | Screen inventory with screenshots, navigation graph, role-access matrix, blocked (data-changing) actions, UI design and accessibility analysis mapped to a target design system | Yes | The UAT application and the Azure OpenAI / APIM endpoint |
| **DB Analyst** (`db-analyst.exe`) | Read-only MySQL connection string | Data dictionary, relationships, storage, stored logic, optional aggregate profiles, findings and migration plan | Yes | MySQL and Azure OpenAI / APIM |
| **Application Log Analyst** (`log-analyst.exe`) | Read-only application log tree | Operational issues, usage, integrations, evidence and regression priorities | Yes | Azure OpenAI / APIM only for local copies |
| **Support Docs Analyst** (`docs-analyst.exe`) | Single document or directory | Requirements, workflows, rules, decisions, acceptance gaps and Excel traceability | Offline preview; AI for `run` | Azure OpenAI / APIM only for local copies |

```mermaid
flowchart LR
  WAR["Deployed WAR/EAR<br/>(copy)"] --> D["1 Legacy Decompiler"]
  D --> DO["work\decompiler-out"]
  DO --> C["2 Source Code Analysis Agents"]
  DO -- "actions.json" --> U["3 AI UI Analyst"]
  U -- "Edge or IE 11, test accounts, read-only" --> APP["Application (UAT)"]
  C --> AOAI["Your Azure OpenAI<br/>(through your APIM)"]
  U --> AOAI
  B["DB Analyst"] -->|"verified TLS, read only"| DB["MySQL 5.7"]
  B --> AOAI
  LOG["Log snapshot"] --> L["Application Log Analyst"] --> AOAI
  DOC["Approved documents"] --> S["Support Docs Analyst"] --> AOAI
```

**What the toolkit analyses.** Java web applications (WAR, or EAR containing WARs) based on servlets and JSP. The deepest deterministic extraction covers Struts 1, Spring XML configuration, Hibernate / JPA, Quartz and `web.xml`. Applications on other Java frameworks are still decompiled and analysed by the AI agents, with fewer deterministic extractions. The UI Analyst works with any browser-based application.

**What never happens.** The tools do not install anything on the application, do not change its data (read-only mode by default), do not send content anywhere except your own Azure OpenAI / APIM endpoint, and do not use GitHub accounts. Passwords and keys are never written to files.

---

## Phase 0: Prepare

Send the checklists below to the people concerned at the start; most of the elapsed time is spent waiting for answers and approvals.

### 0.1 Machine that runs the tools

| Item | Requirement | ✔ |
|---|---|---|
| Operating system | Windows Server 2016/2019/2022 or Windows 10/11, **x64**. **Windows Server 2012 R2**: Decompiler, UI, DB, Log and Support Docs Analysts, see 0.1.1. For the UI Analyst: a desktop (Server with a GUI), since a browser is needed. | ☐ |
| Resources (guidance) | 2 vCPU and 4 GB free RAM minimum; 4 vCPU / 8–16 GB recommended. Run the tools **one at a time**. | ☐ |
| Disk | About 30 × the size of the WAR/EAR for the decompiler, plus about 1 GB for the tools and 1 GB for UI screenshots. | ☐ |
| User account | A named Windows account that can sign in interactively (console or RDP). **No administrator rights are needed** to run the tools. | ☐ |
| Long paths (recommended) | `HKLM\SYSTEM\CurrentControlSet\Control\FileSystem\LongPathsEnabled = 1` (administrator, once). Otherwise keep the installation path short. | ☐ |
| Browser | Microsoft Edge, or Internet Explorer 11 on Windows Server 2012 R2 (needed only for the UI Analyst). | ☐ |
| Java | See 0.2. | ☐ |
| Network | HTTPS (443) to the APIM gateway; HTTP(S) to the UAT application URL. **No other internet access is needed.** | ☐ |
| Database | TCP to MySQL (normally 3306), verified TLS 1.2+, a scoped read-only login and approval for the visible schemas. See [DB prerequisites](db-analysis-agent/PREREQUISITES.md). | ☐ |

If the application server is under business load, run the tools outside business hours, or use another VM in the same network.

### 0.1.1 Application server on Windows Server 2012 R2 (Internet Explorer 11)

Windows Server 2012 R2 is older than the platforms some components support, so the work is split:

| Tool | On Windows Server 2012 R2 | Why |
|---|---|---|
| Legacy Decompiler | **Runs** (with the server's Java 8 or a portable JDK 17) | Python 3.12 supports Windows Server 2012 R2 |
| AI UI Analyst | **Runs**, with `"engine": "ie11"` (Internet Explorer 11) and `"runtime": "direct"` | Edge IE mode and the agent runtime need Windows 10 / Server 2016 or later |
| DB Analyst | **Targeted**; run `check` on the actual server | Direct Chat Completions; no Node.js or browser required |
| Log Analyst | **Targeted**; run `check` on the actual server | Same direct model client; no database connection |
| Support Docs Analyst | **Targeted**; run `preview` and `check` on the actual server | No Office installation required |
| Source Code Analysis Agents | **Does not run.** Copy `work\decompiler-out` to a Windows 10/11 or Server 2016+ machine that reaches the APIM gateway and run the Code Analyst there | Its agent runtime (Node.js) needs Windows 10 / Server 2016 or later |

Additional checks for a 2012 R2 server:

| Item | Requirement | ✔ |
|---|---|---|
| Edition | Windows Server 2012 **R2** (6.3), x64, Server with a GUI. Plain Windows Server 2012 (6.2) is not supported by Python 3.12. | ☐ |
| Windows updates | The Universal C Runtime update **KB2999226** (included in normal patching since 2016). Without it the executables fail with *api-ms-win-crt-runtime-l1-1-0.dll is missing*. Check: `Get-HotFix KB2999226` or the file `C:\Windows\System32\ucrtbase.dll`. | ☐ |
| Internet Explorer | IE 11 (Help → About shows 11.0.x). Compatibility View settings stay as they are: with *Display intranet sites in Compatibility View* on, the analyst sees the application exactly as users do (typically document mode 7) and records the mode in the reports. | ☐ |
| IE settings | One-time setup with `ie11-setup.ps1` (5.2, option C): administrator part once per machine, user part for the account that runs the analyst. | ☐ |
| Certificates | The root CA of the APIM gateway in the Windows store. Old servers that are not updated may miss newer public roots (for example *DigiCert Global Root G2*); the UI Analyst also trusts the public roots bundled with it. | ☐ |
| PowerShell | Version 4.0 is enough. The commands in this guide work on it; where a newer cmdlet is used, the 4.0 alternative is given. | ☐ |

Tested: the `ie11` engine end-to-end (setup script, `check`, exploration of a frameset application with two roles, access check, design analysis) with Internet Explorer 11, IEDriverServer 4.14 and *Display intranet sites in Compatibility View* on, in document modes 5 (quirks) and 7, on Windows Server 2016. Windows Server 2012 R2 runs the same Internet Explorer 11 and driver; the executables rely on Python 3.12, which supports Windows Server 2012 R2. Run `check` first on your server.

### 0.2 Java for the Legacy Decompiler

| Option | Result | Effort |
|---|---|---|
| **Portable JDK 17 or 21** (recommended) — the ZIP of [Microsoft Build of OpenJDK](https://learn.microsoft.com/java/openjdk/download) or [Eclipse Temurin](https://adoptium.net/temurin/releases/), unzipped to e.g. `D:\modernisation\jdk17` | All three decompilers, recompilation check, dependency analysis | No installer, no administrator rights |
| The server's existing **JDK 8** | Two decompilers (CFR, Procyon); recompilation check and dependency analysis work | None |
| The server's existing **JRE 8** (no `javac`) | Two decompilers; recompilation check and dependency analysis are skipped (reported) | None |

Optional: a JDK 8 in addition to JDK 17 (`jdk.recompile_home`) measures recompilation fidelity at the application's original Java level.

### 0.3 Questions for the APIM / Azure OpenAI team

The five AI tools call your Azure OpenAI deployment through API Management. The DB, Log and Support Docs Analysts need Chat Completions with strict JSON schema, not vision or function tools. Send these questions to the team that owns APIM; their answers map one-to-one to the configuration in Phase 2.

| # | Question | Example answer | Goes into |
|---|---|---|---|
| 1 | What is the **Base URL** of the Azure OpenAI API in APIM (APIM portal → APIs → the API → Settings)? | `https://apim-contoso.azure-api.net/aoai/openai` | `ai.endpoint` |
| 2 | Was the API imported in the **classic Azure OpenAI** form (`/openai/deployments/{deployment-id}/…?api-version=…`) or the **Azure OpenAI v1** form (`/openai/v1/…`)? | classic | `ai.api_style` |
| 3 | What is the **subscription key header name** of this API (Settings → Subscription → Header name)? | `api-key` or `Ocp-Apim-Subscription-Key` | `ai.auth_header` |
| 4 | Please issue a **subscription key** for a product that contains this API, for the duration of the analysis. | (secret) | environment variable `AZURE_OPENAI_API_KEY` |
| 5 | Which **deployment name(s)** are routed? We need a model with **image input and JSON-schema (structured) output** for the UI Analyst, and **function/tool calling** for the Code Analyst. A reasoning-capable GPT model covers both. | `gpt-4.1`, `gpt-5-mini` | `ai.model` |
| 6 | Does the API expose **`POST /openai/deployments/{id}/chat/completions`** *and* **`POST /openai/responses`**? The Code Analyst needs `/responses` with reasoning models. | yes / add it | `analysis.wire_api` |
| 7 | Which **api-version** is accepted? | `2025-04-01-preview` | `ai.api_version` |
| 8 | Is the deployment **provisioned (PTU)** or standard (pay-as-you-go)? What **token-per-minute, token-quota and request-size limits** apply in APIM? The UI Analyst sends screenshots (up to ~1 MB per call); the Code Analyst sends large prompts (up to ~100K tokens). | PTU, 100 units; no APIM token limit; 10 MB | sizing, 2.6, `--only` batches |
| 9 | Is **request/response body logging** enabled (Application Insights, Log Analytics, event hub)? If yes, source code and screen content would be copied into those logs. | no / disable for this API | data owner decision |
| 10 | Is the gateway certificate issued by an **internal CA**, or is there **TLS inspection** or an **outbound proxy** on the path from our server? | internal CA, no proxy | Phase 2.4 |
| 11 | Is the gateway reachable from our server (firewall / private DNS)? | yes | Phase 2.5 test |

### 0.4 The application artefact (for the Decompiler)

Ask the application server administrator for a **read-only copy of exactly what is deployed**:

1. Locate the deployed archive:

   | Application server | Typical location |
   |---|---|
   | Apache Tomcat | `%CATALINA_BASE%\webapps\<app>.war`, or the exploded folder `webapps\<app>\` |
   | Oracle WebLogic | Console → Deployments → *Source Path* (or `config.xml` → `<app-deployment><source-path>`) |
   | IBM WebSphere | `<profile>\installedApps\<cell>\<app>.ear` |
   | JBoss / WildFly | `standalone\deployments\` |

2. Copy the WAR/EAR **as deployed** (not a build-server version). Include `WEB-INF\lib`. If business code is in shared server libraries (for example a custom JAR in Tomcat `lib\`), copy those JARs too and place them in `WEB-INF\lib` of the copy.
3. If only an exploded folder exists, copy the folder and repackage it with any JDK: `jar --create --file D:\modernisation\input\app.war -C <copied-folder> .` (or point `artifact` at the folder directly).
4. **If no WAR/EAR exists at all, only `.class` files** (for example copied from a server's class folders): copy all of them, in any folder layout, into one folder, for example `D:\modernisation\input\classes`. Add the application's library JARs and any `.properties` / `.xml` configuration files you can find. The decompiler identifies each class from its bytecode. Expect fewer results than with a complete WAR (see 3.1).
5. Record the hash on both sides: `Get-FileHash <archive> -Algorithm SHA256` (for a folder, keep a file list with hashes: `Get-ChildItem <folder> -Recurse -File | Get-FileHash`).
6. Note, for the modernisation team: application server product and version, JVM version, context path, and server-level configuration outside the archive (data sources, `context.xml` / `server.xml`, schedulers, queues), with secrets removed.

### 0.5 UAT environment and test accounts (for the UI Analyst)

| Item | Requirement | ✔ |
|---|---|---|
| Environment | A **non-production** instance (UAT/SIT) with masked personal data. **Never production.** | ☐ |
| URLs | Application base URL and sign-in page URL. | ☐ |
| Roles | The list of business roles to analyse (for example operator, approver, supervisor, administrator). | ☐ |
| Test accounts | **One account per role**, with exactly that role's access, **without MFA and CAPTCHA**, not used by people during the run (parallel sessions can log each other out). For SSO / Windows Integrated Authentication: one Windows account per role. | ☐ |
| Lockout | Known lockout threshold (`check` signs in once per role). | ☐ |
| Search values | A few valid identifiers that search screens accept (for example customer or order numbers), so screens behind a search can be reached. | ☐ |
| Browser compatibility | Does the application work in **modern Edge**, or only in **Internet Explorer**? Which **Compatibility View** settings do users have (for example *Display intranet sites in Compatibility View*)? (IE needs a one-time setup; see 5.2.) | ☐ |

### 0.6 Approvals

| Approval | Why | Owner | ✔ |
|---|---|---|---|
| Running unsigned executables | `legacy-decompiler.exe`, `code-analyst.exe`, `ui-analyst.exe`, `db-analyst.exe`, `log-analyst.exe`, `docs-analyst.exe`, `copilot-runtime.exe` (and `IEDriverServer.exe` for IE mode). If AppLocker/WDAC is enforced, allow them by path or hash; `SHA256SUMS.txt` lists every hash. | Security | ☐ |
| Support documents | Approve the input set and sanitised business excerpts. See [Docs prerequisites](support-docs-analysis-agent/PREREQUISITES.md). | Business owner | ☐ |
| Logs | Approve the read-only snapshot, aggregate AI evidence and restricted output location. See [Log prerequisites](log-analysis-agent/PREREQUISITES.md). | Application owner | ☐ |
| Database scope | Approve catalog reads and pseudonymous metadata sent to the model. Approve `--profile` separately. | DBA, data owner | ☐ |
| Antivirus exclusion (recommended) | The decompiler writes thousands of small files to `D:\modernisation\work`. | Security | ☐ |
| Data to Azure OpenAI | Decompiled/original source (secrets and card-number patterns masked) and UAT screen content/screenshots are sent to **your** Azure OpenAI deployment. Its region / data zone determines residency. | Data owner | ☐ |
| Confidential outputs | Decompiled source and reports are the application owner's intellectual property. Restrict NTFS permissions on `D:\modernisation\work`. | Data owner | ☐ |
| Third-party components | The build bundles open-source decompilers (Vineflower, CFR, Procyon — Apache 2.0 / MIT), Selenium IEDriverServer, Playwright, and the GitHub Copilot SDK runtime (used only as a local agent runtime, inference goes to your deployment, telemetry off). Review the GitHub Copilot SDK terms if your policy requires it. | Legal / security | ☐ |

### 0.7 Build machine

The executables are built once on a separate Windows x64 machine with **Python 3.12 x64 and internet access** (PyPI or your mirror, Maven Central, GitHub). A developer workstation is usually fine. Requirements and commands are in 1.1–1.2. The target machine itself never needs internet access.

**Checkpoint 0:** all boxes ticked, a build machine is available (0.7), APIM answers received, artefact copied with matching hashes, test accounts working in a browser.

---

## Phase 1: Build, transfer and verify

The tools are delivered as source code. You build the executables once on a **connected build machine**, then copy the result to the target machine, which needs no Python, pip or internet access.

### 1.1 Build machine requirements

| Item | Requirement |
|---|---|
| Operating system | Windows 10/11 or Windows Server 2019/2022, **x64** (the executables are built for the same platform as the target) |
| Python | **3.12 x64** from python.org, with the `py` launcher (or pass `-Python <path to python.exe>`) |
| Internet (HTTPS) | `pypi.org` / `files.pythonhosted.org` (or your PyPI mirror configured for pip), `repo1.maven.org`, `github.com`, `objects.githubusercontent.com` |
| Disk | About 3 GB free |
| Rights | Normal user; no administrator rights needed |

The build downloads and bundles: the Python dependencies, the decompiler jars (checksum-verified against Maven Central), the GitHub Copilot SDK agent runtime, and IEDriverServer.

### 1.2 Build

```powershell
git clone <repository-url> legacy-app-analyzer          # or download the repository as a ZIP and extract it
cd legacy-app-analyzer
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # allows the build scripts in this window only
.\build-release.ps1 -Out C:\build\modernisation          # about 10–20 minutes on the first run
```

It ends with `release ready: C:\build\modernisation (… MB, … files)`. Then package it and record the hash:

```powershell
Compress-Archive C:\build\modernisation C:\build\modernisation.zip
Get-FileHash C:\build\modernisation.zip -Algorithm SHA256
```

Transfer `modernisation.zip` (about 180 MB) to the target machine through your approved channel, and compare the hash there.

### 1.3 Unblock, extract and verify (on the target machine)

```powershell
Unblock-File .\modernisation.zip              # otherwise Windows may block the extracted executables
Expand-Archive .\modernisation.zip -DestinationPath D:\
# PowerShell 4 (Windows Server 2012 R2) has no Expand-Archive; use instead:
#   Add-Type -AssemblyName System.IO.Compression.FileSystem
#   [IO.Compression.ZipFile]::ExtractToDirectory("$PWD\modernisation.zip", 'D:\')
cd D:\modernisation
$bad = Get-Content SHA256SUMS.txt | ForEach-Object { $h, $f = $_ -split '  ', 2; if ((Get-FileHash $f -Algorithm SHA256).Hash -ne $h) { "MISMATCH $f" } }
if ($bad) { $bad } else { 'all files verified' }
```

### 1.4 What you have now

```text
D:\modernisation
├─ legacy-decompiler\      legacy-decompiler.exe, tools\ (decompiler jars)
├─ code-analyst\           code-analyst.exe
├─ ui-analyst\             ui-analyst.exe, drivers\IEDriverServer.exe, ie11-setup.ps1
├─ db-analyst\             db-analyst.exe
├─ log-analyst\            log-analyst.exe
├─ docs-analyst\           docs-analyst.exe
├─ copilot-runtime\        agent runtime for Code and UI Analysts (found automatically)
├─ config\                 decompiler.json, code-analysis.json, ui-agent.json, db-analysis.json, log-analysis.json, docs-analysis.json
├─ input\                  put the WAR/EAR here
├─ work\                   all outputs
├─ README.md               short operator guide
└─ SHA256SUMS.txt
```

Nothing needs to be installed. To remove the toolkit later, delete the folder.

### 1.5 Smoke test

```powershell
.\legacy-decompiler\legacy-decompiler.exe --help
.\code-analyst\code-analyst.exe --help
.\ui-analyst\ui-analyst.exe --help
.\db-analyst\db-analyst.exe --help
.\log-analyst\log-analyst.exe --help
.\docs-analyst\docs-analyst.exe --help
```

Each prints its usage. If Windows reports that the program is blocked, the zip was not unblocked or application control needs the approval from 0.6.

**Checkpoint 1:** `all files verified`, and the six `--help` commands work.

---

## Phase 2: Connect to Azure OpenAI through API Management

### 2.1 Choose the settings from the APIM answers

The common `ai` settings are in `config\code-analysis.json`, `config\ui-agent.json`, `config\db-analysis.json`, `config\log-analysis.json` and `config\docs-analysis.json`.

| APIM answer (0.3) | Setting | Value |
|---|---|---|
| Q1 Base URL | `ai.endpoint` | The Base URL. A trailing `/openai` is accepted. Example: `https://apim-contoso.azure-api.net/aoai` |
| Q2 classic import | `ai.api_style` | `deployments` |
| Q2 v1 import | `ai.api_style` | `v1` |
| Q3 header name | `ai.auth_header` | `api-key`, `Ocp-Apim-Subscription-Key`, or the custom name. Use `Authorization` only if APIM accepts the key as a bearer token. |
| Q5 deployment | `ai.model` | The deployment name, for example `gpt-4.1` |
| Q7 api-version | `ai.api_version` | for example `2025-04-01-preview` (used only with `deployments`) |
| Q6 `/responses` available | `analysis.wire_api` (Code Analyst) | `responses` (default). Use `completions` only with a non-reasoning deployment if `/responses` cannot be added. |
| Extra headers required by your gateway (non-secret) | `ai.headers` | for example `{"x-team": "modernisation"}` |

Common combinations:

| Your setup | `ai.endpoint` | `ai.api_style` | `ai.auth_header` |
|---|---|---|---|
| APIM, classic Azure OpenAI import, header `api-key` | `https://<gateway>/<suffix>` | `deployments` | `api-key` |
| APIM, classic import, APIM default header | `https://<gateway>/<suffix>` | `deployments` | `Ocp-Apim-Subscription-Key` |
| APIM, *Azure OpenAI v1* import | `https://<gateway>/<suffix>` | `v1` | as configured |
| Azure OpenAI directly, no APIM | `https://<resource>.openai.azure.com` | `v1` | `api-key` |

Example `ai` block (Code Analyst; the UI Analyst block is the same plus its `runtime` / `copilot` keys):

```json
"ai": {
  "endpoint": "https://apim-contoso.azure-api.net/aoai",
  "model": "gpt-4.1",
  "api_style": "deployments",
  "api_version": "2025-04-01-preview",
  "auth_header": "Ocp-Apim-Subscription-Key",
  "headers": {},
  "endpoint_env": "AZURE_OPENAI_ENDPOINT",
  "model_env": "AZURE_OPENAI_DEPLOYMENT",
  "api_key_env": "AZURE_OPENAI_API_KEY"
}
```

> The environment variables `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_DEPLOYMENT` **override** `ai.endpoint` / `ai.model` when they are set. Leave them unset if you configure the files, or use them to switch environments without editing files.

### 2.2 Provide the key (every new PowerShell window)

The key is read only from an environment variable of the current PowerShell window, never from a file:

```powershell
$env:AZURE_OPENAI_API_KEY = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'APIM subscription key'))).Password
```

Run all later commands **in the same window**. If you open a new window, set the key again. (A permanent user variable created with `setx` is stored unencrypted in the user profile; use it only if your policy allows.)

### 2.3 Optional: test the gateway directly

Useful to show the APIM team exactly what the tools will call:

```powershell
$base = 'https://<gateway>/<suffix>'                     # without /openai
$dep  = '<deployment-name>'
$hdr  = @{ 'api-key' = $env:AZURE_OPENAI_API_KEY }      # or 'Ocp-Apim-Subscription-Key'
# used by the UI Analyst
Invoke-RestMethod -Method Post -Uri "$base/openai/deployments/$dep/chat/completions?api-version=2025-04-01-preview" `
  -Headers $hdr -ContentType 'application/json' -Body '{"messages":[{"role":"user","content":"Say OK"}],"max_completion_tokens":200}'
# used by the Code Analyst
Invoke-RestMethod -Method Post -Uri "$base/openai/responses?api-version=2025-04-01-preview" `
  -Headers $hdr -ContentType 'application/json' -Body (@{ model = $dep; input = 'Say OK' } | ConvertTo-Json)
```

### 2.4 Certificates and proxies

| Situation | Action |
|---|---|
| Gateway certificate from an internal CA, or TLS inspection | The CA must be in the Windows certificate store (used by the UI and DB Analysts' direct calls). **Also** export it as a Base-64 `.cer`/PEM file and set `$env:NODE_EXTRA_CA_CERTS = 'D:\certs\corp-root.pem'` — the Copilot runtime does not read the Windows store. |
| Outbound proxy to the gateway | `$env:HTTPS_PROXY = 'http://<proxy>:<port>'`, and `$env:NO_PROXY = '<uat-host>'` so the application itself is not proxied. |

### 2.5 Verify

The real verification is each AI tool's `check` command (Phases 4 and 5): it prints the exact URL and header name it uses, makes a real model call (for the agent runtime including one tool call), and prints **READY** or the most likely fix.

| `check` reports | Meaning and fix |
|---|---|
| `HTTP 401 Access denied due to missing subscription key` | `ai.auth_header` does not match the API's header name. |
| `HTTP 401 … invalid subscription key` | Wrong or expired key, or the key's product does not include this API. |
| `HTTP 404 Resource not found` | Wrong `ai.endpoint` path or `ai.api_style`, or the operation (for example `/responses`) is not in the APIM API. |
| `HTTP 404 DeploymentNotFound` | Key and route are fine; `ai.model` is not a deployment behind the gateway. |
| `Function tools with reasoning_effort are not supported … /chat/completions` | Reasoning model: keep `wire_api = "responses"`; the APIM API must expose `POST /responses`. |
| `HTTP 429` | Rate limit (PTU at 100% utilisation, or a tokens-per-minute limit). Waited out and retried automatically; see 2.6. |
| `HTTP 403 … quota` | The APIM token quota of the period is used up; see 2.6. |
| Certificate / `self signed` / `unable to verify` | See 2.4. |
| Timeout | Firewall, DNS or proxy (2.4). |

### 2.6 Provisioned throughput (PTU) and rate limits (HTTP 429)

A provisioned deployment answers **HTTP 429** immediately when its utilisation reaches 100%, with `retry-after-ms` / `retry-after` headers saying when to try again. DB Analyst retries twice before stopping. The UI and Code Analysts handle it as follows:

| Situation | What the tools do | You see |
|---|---|---|
| 429 from the PTU deployment or from an APIM tokens-per-minute limit | Wait exactly as long as the response asks (`retry-after-ms`, else `retry-after`, else exponential back-off), with a little jitter, then retry the same call. All calls of the process pause together, so a saturated deployment is not hammered. Nothing is lost; the run only slows down. | One warning at most every 5 minutes with the running totals; at the end `rate_limited_responses` and `rate_limit_wait_s` in `summary.json` and the report |
| The deployment stays saturated for a long time | Each call keeps waiting up to `ai.retry.max_wait_s` (UI Analyst) or `analysis.rate_limit_max_wait_s` (Code Analyst), default **900 s**; only then is that one call given up (screen or component marked, the run continues and can be completed with `--resume` / by running again). | `still rate-limited (HTTP 429) after waiting …` |
| **403** with a *quota* message (APIM `llm-token-limit` `token-quota` used up) | Stops at once instead of failing every remaining call; writes the reports with what was collected; the state is kept. | `STOPPED EARLY: the gateway's token quota is used up …` — run the same command again (`ui-analyst run --resume`, or `code-analyst run`) after the quota period resets or the quota is raised |

The Code Analyst's agent runtime also retries 429 briefly on its own; the tool's handling above takes over when the runtime gives up.

Recommendations for PTU:
- Run **one AI tool at a time** against the same PTU deployment, and avoid running during the busiest business hours if the PTU is shared with production workloads.
- Watch the **Provisioned-managed utilization V2** metric of the deployment in Azure Monitor during the pilots (4.3, 5.4). `rate_limit_wait_s` in the summaries shows how much time was spent waiting.
- If waits are long: add PTUs, raise the wait budget (for example `"retry": {"max_wait_s": 1800}` in the UI Analyst's `ai` block, `"rate_limit_max_wait_s": 1800` in the Code Analyst's `analysis` block), or ask the Azure team about **spillover** to a standard deployment.
- Do not add an APIM `retry` policy for 429 on this API in addition: the tools already retry, and both layers together multiply the attempts.

**Checkpoint 2:** the APIM settings are filled in the relevant AI configuration files, and the key is set in the current window.

---

## Phase 3: Legacy Decompiler

### 3.1 Put the artefact in place

```powershell
Copy-Item <path-to-copied-archive> D:\modernisation\input\app.war
Get-FileHash .\input\app.war -Algorithm SHA256       # must match the hash recorded on the application server
```

For another file name or an EAR, change `artifact` in `config\decompiler.json`.

**Only `.class` files?** Set `"artifact": "..\\input\\classes"` (the folder from 0.4 step 4). `check` reports `loose classes`. The run still decompiles every class and extracts SQL, integrations, constants and bytecode-level entry points, but without the web descriptors and JSPs there is no `actions.json` (URL mappings), no form validation rules and no JSP inventory. In Phase 5, set `app.declared_paths_file` to `null`. Without the library JARs, the recompilation check covers fewer classes, and the Code Analyst then receives more alternative decompilations to compare; the analysis itself still runs.

### 3.2 Configure `config\decompiler.json`

| Key | Set to |
|---|---|
| `artifact` | `..\\input\\app.war` (relative to `config\`) or an absolute path |
| `jdk.home` | The Java folder from 0.2, for example `D:\\modernisation\\jdk17`. Empty = `JAVA_HOME`, then `java` on the PATH. |
| `jdk.recompile_home` | Optional JDK 8 folder |
| `jdk.heap` | `1g` (raise to `2g`–`4g` for very large applications if memory allows) |
| `app_package_prefix` | Empty (auto-detected), or your package root such as `com/example/app` |
| `decompilers` | Keep all three; Vineflower is skipped automatically on Java 8 |
| `sbom`, `gitleaks` | `false` unless you add `syft.exe` / `gitleaks.exe` and set `syft_path` / `gitleaks_path` |

Use double backslashes in JSON paths.

### 3.3 Check and run

```powershell
.\legacy-decompiler\legacy-decompiler.exe check --config config\decompiler.json
.\legacy-decompiler\legacy-decompiler.exe run   --config config\decompiler.json
```

`check` must end with **READY**. `WARN` lines are informational (for example Java 8 → Vineflower skipped; JRE → recompilation skipped). The run prints the application package prefix, the number of classes, libraries and JSPs, and the **recommended primary decompiler**.

Indicative time: about 1 minute for 100 classes; it grows roughly linearly. The output folder is overwritten on each run.

### 3.4 Review the output (`work\decompiler-out`)

Start with these:

| File | Look for |
|---|---|
| `summary.json` | Counts, timings, and any `*_error` or `notes` (skipped steps and why) |
| `decompiled\fidelity-summary.json` | Coverage, recompile rate and round-trip similarity per decompiler; `recommended_primary` |
| `libraries.csv` | Third-party libraries, flagged end-of-life versions with known CVEs |
| `actions.json`, `webapp.json`, `entrypoints.csv` | All entry points: Struts actions, servlets, filters, listeners, jobs |
| `sql-strings.csv`, `orm-map.json` | Embedded SQL, ORM entities and named queries |
| `integration-strings.csv` | External endpoints and message payloads |
| `config.csv` | Configuration keys (secret values masked) |
| `dead-code.csv` | Unreferenced classes and unmapped actions |
| `decompiled\<tool>\` | The reconstructed sources |

**Checkpoint 3:** `summary.json` has no `decompile_error`, `fidelity-summary.json` shows a coverage close to 100% for the primary decompiler, and `actions.json` exists (not produced for class-only input).

---

## Phase 4: Source Code Analysis Agents

### 4.1 Configure `config\code-analysis.json`

| Key | Set to |
|---|---|
| `input.decompiler_output` | `..\\work\\decompiler-out` (default; the decompiler output) |
| `input.source_dirs` | Optional: original source roots such as `["D:\\src\\app\\src\\main\\java"]`, when available. Exclude test and generated sources. |
| `input.web_dirs` | Optional: `src\\main\\webapp`, `src\\main\\resources` of the original source |
| `output_dir` | `..\\work\\code-analysis-out` |
| `ai.*` | From Phase 2 |
| `analysis.target_stack` | Your modernisation target, in one sentence (default: Java 21 / Spring Boot 3 / React / Azure Container Apps or AKS / Azure SQL or PostgreSQL / Entra ID) |
| `analysis.wire_api` | `responses` (keep, see Phase 2) |
| `analysis.max_model_calls` | Hard budget per run (default 2500) |
| `analysis.max_classes_per_component` | Component size (default 25 classes) |

### 4.2 Check

```powershell
.\code-analyst\code-analyst.exe check --config config\code-analysis.json
```

Expected:

```text
[ok  ] decompiled sources in D:\modernisation\work\decompiler-out\decompiled
[ok  ] deployment <model> at https://<gateway>/<suffix>/openai/responses?api-version=… (style deployments, key in header '<header>'), API key from AZURE_OPENAI_API_KEY
[ok  ] Copilot runtime: D:\modernisation\copilot-runtime\<version>\copilot-runtime.exe
[ok  ] GitHub Copilot runtime -> <model>: OK (tool call ok)
READY
```

If it fails, use the table in 2.5.

### 4.3 Pilot on one package

```powershell
.\code-analyst\code-analyst.exe run --config config\code-analysis.json --prepare-only     # builds the sanitised workspace, no model calls
```

Open `work\code-analysis-out\workspace.json`; the `packages` entry lists the Java packages. Pick a small, business-relevant one and analyse it alone:

```powershell
.\code-analyst\code-analyst.exe run --config config\code-analysis.json --only <com.example.app.package>
```

The pilot shows you, before the full run: the time and the tokens per class (`summary.json` → `calls`, `input_tokens`, `output_tokens`), and the quality of the rules and findings (`modernization-report.html`).

### 4.4 Full run

```powershell
.\code-analyst\code-analyst.exe run --config config\code-analysis.json
```

| Plan for | Guidance |
|---|---|
| Tokens | Roughly **80K input tokens per class** (measured: 77 classes ≈ 6.1M input / 0.23M output tokens). |
| Time | Roughly 1–1.5 minutes per class at 100K TPM; more if the gateway throttles (HTTP 429 is waited out, see 2.6). |
| Interruptions | Runs are **resumable**: run the same command again and it continues where it stopped. `--fresh` discards earlier results. |
| Large codebases | Analyse in batches with `--only pkg1,pkg2`; results accumulate in the same `output_dir`. |
| Incomplete components | A component marked `INCOMPLETE` in the report: re-run with `--only <component>`. |
| Original source later | Use a copy of the config with `input.source_dirs` set and a **new** `output_dir`, then compare the two reports. |

### 4.5 Review the output (`work\code-analysis-out`)

| File | Content |
|---|---|
| `modernization-report.html` | **Start here.** Architecture, component table with strategy (retain … rebuild), target architecture, migration waves, decisions, risks, quick wins, findings and business rules |
| `rules.json` | Business rules: kind, values, file and line (verified against the code), certainty, modernisation note |
| `findings.json` | Security, reliability, data-integrity and obsolete-technology findings with severity, CWE and recommendation |
| `components.json`, `architecture.json`, `modernization-plan.json` | Machine-readable assessment and plan |
| `summary.json`, `run.log` | Counts, token usage, timings, errors |

Every rule and finding quotes the code it is based on; the quote was checked against the cited file, and the line number was computed by the tool, not by the model.

**Checkpoint 4:** `modernization-report.html` contains the architecture, all components (none `INCOMPLETE`) and the migration plan.

---

## Phase 5: AI UI Analyst

### 5.1 Configure `config\ui-agent.json`

| Key | Set to |
|---|---|
| `app.name` | Application name |
| `app.description` | One sentence on what the application does and for whom (gives the agents context) |
| `app.base_url` | UAT URL of the application, for example `https://uat-host/myapp` |
| `app.login_url` | URL of the sign-in page |
| `app.scope_prefixes` | URL path prefixes the analyst may open, for example `["/myapp/"]`. Anything outside is never opened. |
| `app.declared_paths_file` | `..\\work\\decompiler-out\\actions.json` (keep; gives the planner the application's actions as hints, and with `browser.navigation = "urls"` lets the access check also try actions not linked from menus) |
| `app.sample_values` | Valid search values per field label, for example `{"customer id": ["12345"], "order number": ["A-1001"]}` |
| `app.modules` | Optional functional areas, for example `["Customers", "Orders", "Administration"]`; `[]` lets the analyst name them |
| `app.start_paths` | Optional extra paths relative to `base_url`, for example `["/reports/daily.do"]` (planner hints) |
| `browser.navigation` | `clicks` (default): screens are reached only by clicking, like a user; the only URL opened is the entry point (sign-in and landing page). **Keep it for applications where the address stays the same on every screen** (one URL, POST or script navigation, framesets). `urls`: also opens screens by their URL for the direct-URL access check (screens hidden from a role's menu but open by URL), only if every screen has its own URL. |
| `browser.engine` | `edge` (modern Edge), `ie` (Edge in Internet Explorer mode) or `ie11` (Internet Explorer 11, Windows Server 2012 R2); see 5.2 |
| `browser.proxy` | `direct` (default), `system`, or `host:port` |
| `login.mode` | `form` (user name + password), `sso` (Windows / single sign-on) or `none` |
| `login.username_selector`, `password_selector`, `submit_selector` | Only if `check` cannot find the sign-in form: CSS selectors, for example `#userId`, `input[name=pwd]`, `#loginBtn` |
| `login.success_text` | Optional text that appears only after a successful sign-in, for example `Logout` or the user's menu title |
| `roles` | One entry per role: `username`, `password_env` (name of the environment variable that holds the password) and a short `description`. Add or remove roles as needed. |
| `safety.mode` | `read_only` (keep). `probe` submits invalid input to learn validations — only on a disposable environment with the owner's consent. |
| `limits.max_steps_per_role` | Browser actions per role. **30 for the first run**, then 150–300. |
| `limits.menu_sweep_max_clicks` | Clicks per role for the menu sweep, which opens every menu entry the AI-led exploration did not open (default 300; no model calls) |
| `safety.allow_menu_links`, `safety.menu_deny_words` | Menu entries are opened even when their label contains a business word ("Authorise queue", "Run reports"); only sign-out words (`menu_deny_words`) and destructive words block them. Buttons and record actions in grids still follow `safety.deny_words`. |
| `limits.max_minutes`, `limits.max_llm_calls` | Time and call budget per run |
| `design.target_design_system` | Target for the UI component mapping (default Fluent UI React v9) |
| `ai.*` | From Phase 2. `ai.runtime`: `direct` (default, fewer tokens) or `copilot` (agent runtime; needs `/responses` and Windows 10 / Server 2016 or later). On Windows Server 2012 R2 keep `direct`. |

Example `roles` block and passwords:

```json
"roles": {
  "operator": { "username": "uat.operator1", "password_env": "UIA_PWD_OPERATOR", "description": "Records and edits day-to-day data" },
  "approver": { "username": "uat.approver1", "password_env": "UIA_PWD_APPROVER", "description": "Reviews and approves records" },
  "admin":    { "username": "uat.admin1",    "password_env": "UIA_PWD_ADMIN",    "description": "Maintains users and reference data" }
}
```

```powershell
$env:UIA_PWD_OPERATOR = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'operator password'))).Password
$env:UIA_PWD_APPROVER = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'approver password'))).Password
$env:UIA_PWD_ADMIN    = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'admin password'))).Password
```

### 5.2 Choose the browser engine

| Application works in… | Machine | Use | Setup |
|---|---|---|---|
| Modern Edge | Windows 10/11, Server 2016+ | `"engine": "edge"` | None |
| Internet Explorer only | Windows 10/11, Server 2016+ with Edge | `"engine": "ie"` (Edge in IE mode) | B below |
| Internet Explorer only | **Windows Server 2012 R2** (IE 11, no Edge) | `"engine": "ie11"` | C below |

Both IE engines use the bundled `ui-analyst\drivers\IEDriverServer.exe` (`browser.iedriver_path`), honour the user's Compatibility View settings and need an interactive desktop session. `check` reads the IE settings of the current account and prints `ok`, `WARN` or `FAIL` for each, with the fix.

**B. Edge IE mode setup** (administrator, once per machine; or by Group Policy):

```powershell
# 1. Allow Internet Explorer mode in Edge
New-Item 'HKLM:\SOFTWARE\Policies\Microsoft\Edge' -Force | Out-Null
Set-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Edge' -Name InternetExplorerIntegrationLevel -Value 1 -Type DWord
# 2. Let the IE driver keep its connection to the browser (32-bit driver)
$k = 'HKLM:\SOFTWARE\Wow6432Node\Microsoft\Internet Explorer\Main\FeatureControl\FEATURE_BFCACHE'
New-Item $k -Force | Out-Null; Set-ItemProperty $k -Name 'iexplore.exe' -Value 0 -Type DWord
```

Then, for the account that runs the analyst:

3. On Windows Server: Server Manager → Local Server → **IE Enhanced Security Configuration → Users: Off** (or add the application URL to *Trusted sites*).
4. Internet Options → Security: **Protected Mode** set the same (all on or all off) for Internet, Local intranet, Trusted sites and Restricted sites. If policy prevents this, set `"ignore_protected_mode_settings": true` in the `browser` block.
5. Allow pop-ups for the application URL. Keep zoom at 100% and display scaling at 100%.

`browser.iedriver_path` already points at the bundled `ui-analyst\drivers\IEDriverServer.exe`.

**C. Internet Explorer 11 on Windows Server 2012 R2** (`"engine": "ie11"`). The script `ui-analyst\ie11-setup.ps1` (PowerShell 4 compatible) applies the settings; add `-WhatIf` to see the changes first.

```powershell
cd D:\modernisation\ui-analyst
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
# 1. As administrator, once per machine: IE driver key (FEATURE_BFCACHE), IE Enhanced Security Configuration off,
#    no IE first-run dialog. Accounts signed in at that moment must sign out and in again.
.\ie11-setup.ps1 -Machine
# 2. As the Windows account that runs the analyst (normal PowerShell, no administrator rights):
.\ie11-setup.ps1 -IntranetSite <uat-host>          # for example -IntranetSite app-uat.corp.local
```

The user part sets Protected Mode to the same value in all four zones (off by default; `-ProtectedMode On` for all on), turns Enhanced Protected Mode off and sets the zoom to 100%. `-IntranetSite` adds the application host to the **Local intranet** zone, which is how users normally reach it, so that the *Display intranet sites in Compatibility View* setting applies to the analyst too. Leave it out if the users' PCs place the application in another zone. The script never changes Compatibility View settings.

If the same settings are enforced by Group Policy, the policy wins; `check` shows the effective values. If Protected Mode cannot be made equal in all zones, set `"ignore_protected_mode_settings": true` in the `browser` block (less reliable). Also keep display scaling at 100% and allow pop-ups for the application URL.

Example `browser` and `ai` settings for Windows Server 2012 R2:

```json
"browser": {
  "engine": "ie11",
  "iedriver_path": "..\\ui-analyst\\drivers\\IEDriverServer.exe",
  "ignore_protected_mode_settings": false,
  "proxy": "direct",
  "page_timeout_s": 60,
  "window": [1600, 1000]
},
"ai": { "runtime": "direct", "...": "APIM settings from Phase 2" }
```

### 5.3 Check

Run in an **interactive desktop session** (console or an RDP window that stays open and not minimised):

```powershell
.\ui-analyst\ui-analyst.exe check --config config\ui-agent.json
```

Expected:

```text
[1/3] model <model> at https://<gateway>/<suffix>/openai/deployments/<model>/chat/completions?api-version=… (style deployments, key in header '<header>')
      ok (OK)
[2/3] browser engine 'edge'
[3/3] login as operator ... ok
[3/3] login as approver ... ok
READY
```

`check` signs in once per role (mind the lockout threshold). If a login fails, see the troubleshooting table.

With `"engine": "ie11"` the browser step lists the Internet Explorer settings, and each login shows the document mode the application rendered in (5 = quirks mode, 7 = IE 7 / Compatibility View):

```text
[2/3] browser engine 'ie11'
      [ok  ] Internet Explorer 11.0.x on Windows 6.3 build 9600
      [ok  ] IEDriverServer at D:\modernisation\config\..\ui-analyst\drivers\IEDriverServer.exe
      [ok  ] FEATURE_BFCACHE iexplore.exe = 0
      [ok  ] Protected Mode off in all four zones
      [ok  ] Enhanced Protected Mode off
      [ok  ] IE Enhanced Security Configuration off for users
      [ok  ] IE zoom 100%
      [ok  ] display scaling 100%
      [ok  ] Compatibility View for intranet sites: on (...; kept as users see it)
[3/3] login as operator ... ok (IE document mode 7)
READY
```

Any `FAIL` line makes the result NOT READY and names the fix (usually: run `ie11-setup.ps1` again as the analysis account, or `-Machine` as administrator).

### 5.4 Pilot run, then full run

```powershell
# pilot: one role, limits.max_steps_per_role = 30
.\ui-analyst\ui-analyst.exe run --config config\ui-agent.json --roles operator
# full run: all roles, raised limits
.\ui-analyst\ui-analyst.exe run --config config\ui-agent.json
# UI design analysis of the explored screens
.\ui-analyst\ui-analyst.exe design --config config\ui-agent.json
```

| Option | Use |
|---|---|
| `run --resume` | Continue an interrupted run |
| `run --roles a,b` | Run a subset of roles |
| `run --runtime copilot` | Use the agent runtime for this run (more autonomous, more tokens) |
| `design --redo` | Re-measure the screens and redo the design audit |
| `components --redo` | Redo the AI component and feature analysis (measurements are kept) |
| `report` / `report --no-ai` | Rebuild the reports from `state.json` |

Do not use the mouse or keyboard in the analyst's browser window while it runs. Expect 1–3 minutes per new screen (screenshot + analysis) and 20–100 seconds per browser restart between roles.

### 5.5 Review the output (`work\ui-analysis-out`)

| File | Content |
|---|---|
| `report.html` | **Start here.** Screens per role and module, navigation, role-access matrix, blocked actions, coverage |
| `screens.json`, `screenshots\<role>\` | Screen inventory (purpose, fields, validations shown, actions) with one screenshot per screen |
| `components\component-report.html` | **Component and feature analysis.** Feature catalogue per module; for every screen each button, link, field, list, radio group, grid, menu and form with its properties (required, length, format, options, defaults), behaviour (submits, confirms, opens pop-up, cascades), validations (from attributes and page scripts, with the exact messages) and availability per role; components that differ between roles |
| `components\component-inventory.csv`, `features.csv`, `validation-rules.csv`, `role-differences.csv` | The same as datasets, for the specification of the new screens |
| `role-matrix.csv` | Which role reaches which screen by clicking (plus direct-URL attempts when `browser.navigation = "urls"`) |
| `blocked-actions.csv` | Data-changing actions the safety guard did **not** execute (evidence of each role's write capabilities) |
| `transitions.csv` | Navigation graph |
| `menu-coverage.csv` | Every menu entry per role: opened or not, and why not |
| `design\design-report.html` | Design system, components, tokens, accessibility and usability issues, legacy technology, mapping to the target design system |
| `crawler-sessions.txt` | Session IDs of the analyst, to exclude its traffic from server-log analyses |
| `llm-calls.jsonl`, `run.log` | Model calls (no content) and run log |

If important screens are missing, open the sections *Why exploration ended* and *Menu entries never opened* in `report.html`:

- **Entry blocked:** the label contains a word from `safety.menu_deny_words`; remove the word if the entry only navigates.
- **Entry not tried:** raise `limits.menu_sweep_max_clicks` / `limits.max_minutes`.
- **Screen behind a search:** add search values (`app.sample_values`).

Then run again with `--resume`. Also send `summary.json`, `report.md` and `menu-coverage.csv` to the team, with the names of the missing screens and how users open them.

**Checkpoint 5:** `report.html` lists screens for every role, `role-matrix.csv` is plausible to the application owner, and `components\component-report.html` and `design\design-report.html` exist.

---

## Phase 5B: DB Analyst

Independent of Phases 3–5. For MySQL 5.7.39 on RHEL 7.9, run from the Windows machine, not on the database server. Follow the [DB Analyst guide](db-analysis-agent/README.md) for connection string formats, permissions and troubleshooting. Enter the APIM settings in `config\db-analysis.json`. Supply `mysql_ca_file` for a private PEM CA chain if needed.

```powershell
.\db-analyst\db-analyst.exe check --config config\db-analysis.json
.\db-analyst\db-analyst.exe run --config config\db-analysis.json
```

Enter the connection string only at the hidden prompt or through process-only `DB_CONNECTION_STRING`. A named database restricts scope; otherwise **all accessible non-system schemas** are analysed. `check` must print `READY` before proceeding. Only after separate approval, add `--profile` to `run` for bounded local aggregates (50 InnoDB tables, 20 columns each, 1,000 rows per table). No row values are returned. The connection closes before the agent sends pseudonymous catalog facts to the model.

**Checkpoint 5B:** open `work\db-analysis-out\<UTC run>\report.html` and confirm scope, visibility gaps and skipped profiles with the DBA. Keep `analysis.json` and `report.md` confidential.

---

## Phase 5C: Application Log Analyst

Run independently of the previous agents. Configure `config\log-analysis.json` as in Phase 2. Replace the example directory with an approved log snapshot. Do not put output inside it.

```powershell
.\log-analyst\log-analyst.exe check "D:\TFC11\logs"
.\log-analyst\log-analyst.exe run   "D:\TFC11\logs"
```

The analyst reads nested directories, rotations, gzip and ZIP archives. Duplicate file content is counted once. Only aggregate evidence goes to the model. See the [operator guide](log-analysis-agent/README.md) for masking, file size and coverage limits.

**Checkpoint 5C:** review `work\log-analysis-out\<UTC run>\report.html` for skipped files, timeline, frequent errors, HTTP activity and background work. Trace a few pattern IDs to their original files and lines. Treat recommendations as hypotheses and protect all reports.

---

## Phase 5D: Support Docs Analyst

Use one file or an approved directory containing DOCX, text-based PDF, TXT and Markdown documents. A read-only local `preview` requires no AI credentials:

```powershell
.\docs-analyst\docs-analyst.exe preview "D:\approved-documents"
```

Review `preview_batches` in `work\docs-analysis-out\<preview>\analysis.json`. Filtering is not comprehensive PII detection. If necessary, redact a copy and repeat. After approval, configure `config\docs-analysis.json` as in Phase 2. Use the same unchanged input:

```powershell
.\docs-analyst\docs-analyst.exe check "D:\approved-documents"
.\docs-analyst\docs-analyst.exe run   "D:\approved-documents"
```

**Checkpoint 5D:** review the HTML assessment and `traceability.xlsx`. Follow requirement and evidence IDs to the document location. Validate suspected conflicts, unconfirmed scenario links and missing criteria with business owners. See the [operator guide](support-docs-analysis-agent/README.md) for limits and supported layouts.

---

## Phase 6: Review the results

Suggested review sessions:

| Session | Participants | Material |
|---|---|---|
| Inventory and technical debt | Architect, application support | Decompiler `libraries.csv`, `entrypoints.csv`, `dead-code.csv`; Code Analyst architecture section |
| Business rules | Business analyst, key users | Code Analyst `rules.json` / report rules section; UI Analyst screen validations and `components\validation-rules.csv`. Confirm, correct or reject each rule. |
| Requirements and acceptance | Business owner, test lead | Compare the Support Docs Analyst register with code, UI and log evidence. Distinguish proposed behaviour from observed behaviour and test results. |
| Features and screen specification | Business analyst, product owner, UX | UI Analyst `components\features.csv` and `component-report.html` (every control with its behaviour and validations) |
| Security and risk | Security, architect | Code Analyst `findings.json` (by severity, with CWE) |
| Access model | Application owner, security | UI Analyst `role-matrix.csv`, `blocked-actions.csv`, `components\role-differences.csv` |
| Target and migration plan | Architects, programme lead | Code Analyst migration waves, decisions, risks, quick wins; UI Analyst design mapping |
| Database | DBA, architect, data owner | DB Analyst findings, schema inventory, relationships, stored logic and migration advice; compare with source SQL and ORM mappings |

AI-generated content is evidence-based but must be validated by people who know the application. Items marked *Probable* or *To verify* need confirmation.

To share results outside the analysis machine, copy the HTML reports and JSON/CSV files only; the folders `decompiled\`, `unpacked\` and `workspace\` contain the full source and should stay on the controlled machine.

---

## Phase 7: Close down

1. Ask the APIM team to **revoke or rotate the subscription key**.
2. Close the PowerShell windows (environment variables with key and passwords disappear). If `setx` was used, remove those variables.
3. Disable or reset the UI test accounts if they were created for the analysis.
   Ask the DBA to revoke temporary database access and remove `DB_CONNECTION_STRING` from any remaining session.
4. Archive the reports according to your retention policy; **delete** `work\decompiler-out\decompiled`, `unpacked` and `work\code-analysis-out\workspace` when no longer needed.
5. Remove application-control and antivirus exceptions created for the toolkit, and the IE mode settings if they were added only for it.
6. Delete `D:\modernisation` when finished.

---

## Troubleshooting

| Symptom | Tool | Fix |
|---|---|---|
| "Windows protected your PC" / blocked executable | all | `Unblock-File` the zip before extracting (or re-extract); application-control approval (0.6) |
| `build-release.ps1 cannot be loaded … not digitally signed` / `running scripts is disabled` | build | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in the same window (1.2) |
| `pip install failed` during the build | build | No access to PyPI: configure pip for your mirror (`pip config set global.index-url <mirror>/simple`) or allow `pypi.org` / `files.pythonhosted.org` |
| `Copilot runtime download failed` / `IEDriverServer download failed` / `fetch-tools failed` | build | Allow `github.com`, `objects.githubusercontent.com` and `repo1.maven.org` on the build machine |
| `java not found` | Decompiler | Set `jdk.home` to the Java folder (the one containing `bin\java.exe`) |
| `vineflower skipped` / `recompilation skipped` | Decompiler | Informational: Java 8 or JRE. Use a portable JDK 17 for the full result. |
| Very slow decompilation | Decompiler | Antivirus exclusion for `work\`; keep `jdk.heap` at 1g on small machines |
| File-not-found deep in `decompiled\` | Decompiler | Enable long paths, or use a shorter installation path |
| 401 / 404 / `DeploymentNotFound` / TLS / 429 | AI tools | See the table in 2.5 |
| `still rate-limited (HTTP 429) after waiting …` | AI tools | The PTU deployment stayed saturated longer than the wait budget: add capacity, run outside peak hours, or raise `ai.retry.max_wait_s` / `analysis.rate_limit_max_wait_s` (2.6); then resume |
| `STOPPED EARLY: the gateway's token quota is used up` | AI tools | APIM token quota for the period is spent: wait for the reset or ask for a higher quota, then run the same command again (UI Analyst with `--resume`) |
| `the model replied but did not call the test tool` | AI tools | The deployment does not support function calling; use another deployment |
| `attempt 1/2 failed: no session activity` | Code Analyst | The watchdog recovered a stalled session; no action unless both attempts fail, then re-run with `--only <package>` |
| Component `INCOMPLETE` / plan missing | Code Analyst | Run the same command again (resumes) or `--only <component>` |
| Configuration error about the endpoint in an unattended run | AI tools | No console to prompt: set `ai.endpoint` / `ai.model` in the file |
| Login fails in `check` | UI Analyst | Verify the account in a normal browser; set `login.*_selector` and `login.success_text`; for SSO use `login.mode = "sso"` and run under that role's Windows account |
| `Edge IE mode did not start` | UI Analyst | Complete 5.2 B (policy, `FEATURE_BFCACHE`, IE ESC, Protected Mode); interactive, non-minimised session |
| `Internet Explorer 11 did not start` / `Unexpected error launching Internet Explorer` | UI Analyst (`ie11`) | Run `ie11-setup.ps1 -Machine` (administrator) and `ie11-setup.ps1` (analyst account), sign out and in, close all IE windows; `check` lists the setting that is still wrong |
| `FAIL Protected Mode differs between zones` | UI Analyst (IE) | `ie11-setup.ps1` (or Internet Options → Security, same Protected Mode in all four zones); if policy forbids it, `"ignore_protected_mode_settings": true` |
| Login hangs or the IE window stops responding after the first page | UI Analyst (IE) | `FEATURE_BFCACHE` missing (`ie11-setup.ps1 -Machine`), or an IE dialog (first-run, security warning) is open: close it and run again |
| `api-ms-win-crt-runtime-l1-1-0.dll is missing` | all (Server 2012 R2) | Install Windows update KB2999226 (Universal C Runtime) |
| `ai.runtime 'copilot' needs Windows 10 / Windows Server 2016 or newer` | UI Analyst (Server 2012 R2) | Set `ai.runtime` to `direct` |
| Document mode in the report differs from what users see | UI Analyst (IE) | The application host is in another security zone for the analyst than for users: `ie11-setup.ps1 -IntranetSite <host>`, or align the zone with the users' Group Policy |
| `CERTIFICATE_VERIFY_FAILED` on Server 2012 R2 | UI Analyst | The gateway's root CA is missing: import it into *Trusted Root Certification Authorities* of the computer |
| Session start takes ~2 minutes | UI Analyst | Keep `browser.proxy = "direct"` or set an explicit `host:port` |
| Blank screenshots | UI Analyst | The RDP window was minimised; keep it open |
| Screens behind a search never reached | UI Analyst | Add `app.sample_values` |
| Roles log each other out | UI Analyst | Make sure nobody else uses the test accounts during the run |

### Asking for help

Send, with secrets removed:
- the full output of the failing `check` command (it never prints keys or passwords);
- the tool version (`--help` header) and the repository commit you built from (`git rev-parse --short HEAD`);
- for runs: `summary.json` and the last 100 lines of `run.log` from the output folder;
- the `ai` block of the configuration (it contains no key).

Do not send decompiled source, screenshots or reports unless your data owner has approved it.

---

## Frequently asked questions

**Does anything get installed on the application server?** No. The toolkit is a folder; delete it to remove it. Java can be a portable ZIP.

**Can it damage the application or its data?** The decompiler reads a copy of the archive. The UI Analyst runs in read-only mode: buttons and links that look like save, submit, approve, delete, pay, cancel or log out (English and Arabic keywords) are never clicked and are listed in `blocked-actions.csv` instead. Use a UAT instance regardless.

**What is sent to the AI model?** Only to your Azure OpenAI deployment (through your APIM): sanitised source code and configuration (Code Analyst), and page text, form structure and screenshots (UI Analyst). Credential assignments, secret-looking values, high-entropy literals and card-number patterns are masked before sending.

**Is GitHub involved?** No GitHub account is used and nothing is sent to GitHub. The GitHub Copilot SDK runtime is used only as a local agent engine with your own model endpoint (bring your own key); its telemetry is disabled.

**How much will it cost?** Code Analyst: about 80K input tokens per class. UI Analyst: a few thousand tokens per model call, roughly 5–15 calls per new screen with the `direct` runtime (about 45K tokens per screen with `copilot`), plus one component-analysis call per screen (measured: about 4–8K tokens and 30 seconds per screen; more for screens with very many controls). Run the pilots in 4.3 and 5.4 to measure your own figures.

**We obtained the original source later. What now?** Run the Code Analyst again with `input.source_dirs` (and optionally `input.decompiler_output` for the deterministic evidence) into a new `output_dir`, then compare the reports.

**Can the tools run without a person present?** The Decompiler and Code Analyst can run unattended (for example a scheduled task) if `ai.endpoint` / `ai.model` are in the file and the key is available to that account. The UI Analyst needs an interactive desktop session.

**Can we run on a Python installation instead of the executables?** Yes: each package folder in the repository has `install.ps1`, a README and a PREREQUISITES document.

---

## Appendix A: Command reference

| Purpose | Command |
|---|---|
| Decompiler preflight | `.\legacy-decompiler\legacy-decompiler.exe check --config config\decompiler.json` |
| Decompile | `.\legacy-decompiler\legacy-decompiler.exe run --config config\decompiler.json` |
| Code Analyst preflight | `.\code-analyst\code-analyst.exe check --config config\code-analysis.json` |
| Workspace only | `.\code-analyst\code-analyst.exe run --config config\code-analysis.json --prepare-only` |
| Analyse packages | `.\code-analyst\code-analyst.exe run --config config\code-analysis.json --only <pkg>[,<pkg>]` |
| Analyse all / resume | `.\code-analyst\code-analyst.exe run --config config\code-analysis.json` |
| Start over | `.\code-analyst\code-analyst.exe run --config config\code-analysis.json --fresh` |
| UI preflight | `.\ui-analyst\ui-analyst.exe check --config config\ui-agent.json` |
| UI exploration | `.\ui-analyst\ui-analyst.exe run --config config\ui-agent.json [--roles a,b] [--resume]` |
| UI design analysis | `.\ui-analyst\ui-analyst.exe design --config config\ui-agent.json [--redo]` |
| UI component and feature analysis | `.\ui-analyst\ui-analyst.exe components --config config\ui-agent.json [--redo]` |
| Rebuild UI report | `.\ui-analyst\ui-analyst.exe report --config config\ui-agent.json [--no-ai]` |
| Verbose logging | add `-v` before the command, for example `.\code-analyst\code-analyst.exe -v check --config …` |

## Appendix B: Environment variables

| Variable | Used by | Purpose |
|---|---|---|
| `AZURE_OPENAI_API_KEY` | AI tools | APIM subscription key (or Azure OpenAI key) — **required** |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` | AI tools | Optional; override `ai.endpoint` / `ai.model` |
| `UIA_PWD_<ROLE>` (names from `roles.*.password_env`) | UI Analyst | Test account passwords — **required** for `form` login |
| `NODE_EXTRA_CA_CERTS` | AI tools | PEM file with the internal CA for the agent runtime |
| `HTTPS_PROXY`, `NO_PROXY` | AI tools | Outbound proxy settings |
| `JAVA_HOME` | Decompiler | Used when `jdk.home` is empty |

## Appendix C: Readiness sign-off

| # | Item | Owner | Done |
|---|---|---|---|
| 1 | Machine meets 0.1; Java available (0.2); build machine available (0.7) | Server admin | ☐ |
| 2 | APIM answers received (0.3); key issued; body logging decision taken | APIM team, data owner | ☐ |
| 3 | Artefact copied with matching SHA-256 (0.4) | Application server admin | ☐ |
| 4 | UAT URL, roles, test accounts without MFA, search values (0.5) | Application owner | ☐ |
| 5 | Executables and data flow approved (0.6) | Security, data owner | ☐ |
| 6 | Release built and verified, `--help` works (Phase 1) | Operator | ☐ |
| 7 | `legacy-decompiler check` READY and run complete (Phase 3) | Operator | ☐ |
| 8 | `code-analyst check` READY; pilot reviewed; full run complete (Phase 4) | Operator, architect | ☐ |
| 9 | `ui-analyst check` READY; pilot reviewed; full run and design complete (Phase 5) | Operator, application owner | ☐ |
| 10 | Results reviewed (Phase 6); close-down done (Phase 7) | Programme lead | ☐ |
