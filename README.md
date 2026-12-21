# Legacy application modernisation toolkit

> **Disclaimer:** this toolkit must not be used directly in production. Your internal security teams must review it before use. It was developed for Microsoft services only (Azure OpenAI, Azure API Management, Microsoft Edge / Internet Explorer, Windows). See [DISCLAIMER.md](DISCLAIMER.md).

Six tools recover how a legacy application works from its archive, source, UI, database, application logs and supporting documents. The five AI tools use **your existing Azure OpenAI deployment**, called directly or through **Azure API Management (APIM)**, with an API key or APIM subscription key. No Azure provisioning, Azure CLI or Entra ID sign-in is needed.

## Start here

**New to the toolkit? Follow the step-by-step [HANDOVER-GUIDE.md](HANDOVER-GUIDE.md)**: preparation checklists, the questions for your APIM team, installation, configuration and running each tool, reviewing the results, troubleshooting and close-down.

| If… | Do this |
|---|---|
| **The target Windows server has no Python or internet access** (typical application server) | Build the executables once on a connected Windows machine with Python 3.12 x64 (`.\build-release.ps1 -Out C:\build\modernisation`), copy the folder to the server, then follow its `README.md` (the same file as [release-template/README.md](release-template/README.md)). Python, pip and installation are not needed on the server. Provide network access to APIM / Azure OpenAI and the relevant application or database. Details in Phase 1 of the guide. |
| **You prefer a Python installation on an analysis VM** | Use each package's `install.ps1` and README (below). |

**What to prepare** (details in each package's PREREQUISITES):

1. A copy of the deployed **WAR/EAR**, and Java on the machine that runs the decompiler (a portable JDK 17 ZIP is best; Java 8 works).
2. From the APIM / Azure OpenAI team: the **endpoint**, **deployment name**, **subscription key header** and a **key**. Section *Azure OpenAI behind API Management* below lists the exact questions.
3. For the UI Analyst: the **UAT URL**, **one test account per role** (no MFA or CAPTCHA), and Microsoft Edge on the machine.
4. For the DB Analyst: a **read-only MySQL 5.7 connection string**, database network access and a trusted TLS certificate. See [DB prerequisites](db-analysis-agent/PREREQUISITES.md).
5. For the Log Analyst: a **readable directory** containing application logs, preferably a stable copy. See [Log prerequisites](log-analysis-agent/PREREQUISITES.md).
6. For the Support Docs Analyst: **a document or directory** containing DOCX, text PDF, TXT or Markdown files. See [Docs prerequisites](support-docs-analysis-agent/PREREQUISITES.md).

**What it analyses:** Java web applications (WAR, or EAR with WARs) built on servlets/JSP. The deepest deterministic extraction covers Struts 1, Spring XML configuration, Hibernate / JPA, Quartz and `web.xml`. Other Java frameworks are decompiled and analysed by the AI agents with fewer deterministic extractions. The UI Analyst works with any browser-based application.

## The six tools

Each one has its own installer, configuration, README and **PREREQUISITES**. They can run on the same Windows machine, including the application server itself, or on separate VMs.

| Package | Folder | What it does | Uses AI | Touches the application VM |
|---|---|---|---|---|
| **AI UI Analyst** | [ui-analysis-agent](ui-analysis-agent/README.md) | Signs in as each business role through Edge (standard or IE mode) or Internet Explorer 11. Explores the screens safely in read-only mode and checks role access. Inventories every component (properties, behaviour, validations, per-role availability) and the features of each screen. Produces a functional and UI design analysis for modernisation. | Yes (Azure OpenAI; optional Copilot SDK runtime) | Browser access to a **UAT** instance with test accounts |
| **Legacy Decompiler** | [code-decompiler](code-decompiler/README.md) | Extracts descriptors, configuration, SQL, integrations and entry points from the deployed WAR/EAR. Reconstructs the source with three decompilers and measures their fidelity. | No (deterministic, offline) | A read-only **copy** of the deployed artifact |
| **Source Code Analysis Agents** | [source-code-analysis-agent](source-code-analysis-agent/README.md) | Architect, component, cross-cutting and planner agents analyse the decompiled or original source. They produce verified business rules, findings, component assessments and a migration plan. | Yes (Azure OpenAI through the GitHub Copilot SDK runtime) | None |
| **DB Analyst** | [db-analysis-agent](db-analysis-agent/README.md) | Discovers MySQL schema, relationships, indexes and stored logic. Produces evidence, migration findings and optional bounded aggregate profiles. | Yes (direct Azure OpenAI/APIM) | Read-only database connection; no application access |
| **Application Log Analyst** | [log-analysis-agent](log-analysis-agent/README.md) | Discovers logs, rotations and archives; identifies recurring problems, application activity and modernisation priorities. | Yes (direct Azure OpenAI/APIM) | Read-only directory or copy |
| **Support Docs Analyst** | [support-docs-analysis-agent](support-docs-analysis-agent/README.md) | Maps requirements, roles, workflows, rules, acceptance criteria, gaps and decisions to evidence and an Excel traceability workbook. | Offline preview; full review via Azure OpenAI/APIM | Read-only document or directory |

```mermaid
flowchart LR
  APP["Application VM<br/>(Windows Server, UAT)"]
  subgraph DEV["On-prem development / analysis VM (Windows Server)"]
    D["Legacy Decompiler"] --> DO["decompiler-out"]
    DO --> C["Source Code Analysis Agents"]
    SRC["Original source<br/>(when obtained)"] -.-> C
    DO -. "actions.json" .-> U["AI UI Analyst"]
  end
  APP -- "copy of WAR/EAR" --> D
  U -- "Edge IE mode, test accounts" --> APP
  U --> F["Azure OpenAI<br/>existing deployment"]
  C --> F
  DB["DB Analyst"] -->|"read only"| MYSQL["MySQL 5.7"]
  DB --> F
  LOG["Log directory"] --> L["Application Log Analyst"] --> F
  DOC["Approved support documents"] --> S["Support Docs Analyst"] --> F
```

## Recommended order

1. **Legacy Decompiler.** Copy the deployed artifact from the application VM and run `legacy-decompiler run`.
2. **Source Code Analysis Agents.** Run them on the decompiler output. When the original source code is obtained, run them again with `input.source_dirs` into a new `output_dir`, and compare the two reports.
3. **AI UI Analyst.** Run it on the UAT instance, with `app.declared_paths_file` pointing at the decompiler's `actions.json`, then run `ui-analyst design`.
4. **DB Analyst.** Run independently of the other tools. Use `db-analyst check` then `db-analyst run` with `--config config\db-analysis.json`. Add `--profile` only with approval.
5. **Log Analyst.** Run independently with `log-analyst check "D:\logs"` then `log-analyst run "D:\logs"`. The packaged executable discovers its configuration automatically.
6. **Support Docs Analyst.** Run `docs-analyst preview "D:\documents"` locally, approve sanitised excerpts, then `check` and `run`. Compare the expected behaviour with observed code, UI and logs.

## Prerequisites at a glance

The DB, Log and Support Docs Analysts target Windows Server 2012 R2 x64 with KB2999226 or newer and use Python 3.12 x64 for the build only. All three use Azure OpenAI/APIM Chat Completions with structured outputs for AI review. Only DB Analyst needs MySQL access. The other tools have these requirements:

| | AI UI Analyst | Legacy Decompiler | Source Code Analysis Agents |
|---|---|---|---|
| Windows Server 2016/2019/2022 x64 | Desktop Experience, interactive session | Core or Desktop | Core or Desktop |
| Windows Server 2012 R2 x64 (KB2999226) | Yes: `engine = "ie11"`, `ai.runtime = "direct"` | Yes | No (Node.js-based runtime needs Server 2016+); run it on another machine |
| Python | 3.12 x64 (none with the executable build) | 3.10+ (none with the executable build) | 3.12 x64 (none with the executable build) |
| Java | none | JDK 17/21 recommended (portable ZIP is fine); Java 8 JDK or JRE works with documented reductions | none |
| Browser | Edge; IE mode settings (administrator, once) and IEDriverServer for `engine = "ie"`; Internet Explorer 11 and `ie11-setup.ps1` for `engine = "ie11"` | none | none |
| Other tools | Optional: Playwright, Copilot runtime (both in the executable build) | Optional: `syft.exe`, `gitleaks.exe` | Copilot runtime (`copilot-runtime.exe`, in the executable build) |
| Azure OpenAI (existing, direct or via APIM) | Endpoint or APIM URL, deployment (vision, structured outputs), key in `AZURE_OPENAI_API_KEY` | none | Endpoint or APIM URL, deployment (Responses API, tool calling), key in `AZURE_OPENAI_API_KEY` |
| Application VM | UAT URL, one test account per role, no MFA/CAPTCHA | Read-only copy of the deployed artifact plus SHA-256 hash | none |
| Containers / Docker | not used | not required (`runner = local`) | not used |

Each package's `check` command verifies its prerequisites and prints **READY** or **NOT READY**. For the AI packages it makes a real model call; through the Copilot runtime, that call includes a tool call.

## Azure OpenAI behind API Management

All five AI packages share these `ai` settings (details in each README):

| Key | Typical APIM value |
|---|---|
| `endpoint` | `https://<apim-gateway>/<api-url-suffix>` |
| `model` | deployment name |
| `api_style` | `deployments`: `/openai/deployments/<name>/…?api-version=` (classic import); `v1`: `/openai/v1/…`; `base_url`: OpenAI-compatible URL used as is |
| `api_version` | `2025-04-01-preview` |
| `auth_header` | `api-key` or `Ocp-Apim-Subscription-Key` (whichever the APIM API uses) |
| key | APIM subscription key in `AZURE_OPENAI_API_KEY` |

The APIM API must expose `POST …/deployments/{id}/chat/completions` (UI, DB, Log and Support Docs Analysts) and `POST …/responses` (Source Code Analysis Agents, and the UI Analyst `copilot` runtime). Reasoning models accept function tools only through the Responses API.

## Running on the application server (executables)

`build-release.ps1` (or each package's `build_exe.ps1`) creates PyInstaller **folder** builds. Nothing is unpacked to `%TEMP%`, which suits AppLocker/WDAC and antivirus; Python and pip are not needed on the server. The decompiler still needs a Java runtime. On a small server, run the tools one at a time and set the decompiler's `jdk.heap` to `1g`.

## Offline installation (no internet on the VMs)

On a connected machine:

1. Download the Python wheels: `pip download <package-folder>[extras] -d D:\wheels`.
2. Download the decompiler jars: `legacy-decompiler fetch-tools`.
3. Download the Copilot runtime (`python -m copilot download-runtime`, or `ui-analysis-agent\build_exe.ps1 -WithCopilot`).
4. Download IEDriverServer, `syft.exe` and `gitleaks.exe`.

Copy everything to the VMs. Then:

- install the packages with `install.ps1 -Wheelhouse D:\wheels`;
- set `tools_dir`, `analysis.cli_path` / `ai.copilot.cli_path`, `browser.iedriver_path`, `syft_path` and `gitleaks_path`.

## Data handling summary

- **No passwords or keys in configuration files.** Role passwords and the Azure OpenAI API key or APIM subscription key come from environment variables. Set the endpoint and deployment name in the configuration or environment. The key is sent only in the configured header; no Windows or Azure CLI identity token is ever sent to the endpoint.
- **What reaches the model.** Only your Azure OpenAI deployment (directly or through your APIM) receives content: screen text and screenshots, sanitised code or pseudonymous database metadata. Secret-looking values and card numbers are masked before sending. No GitHub sign-in is used and Copilot runtime telemetry is off by default.
- **Confidential outputs.** Decompiled sources and analysis outputs are confidential. Restrict folder permissions, and apply your retention policy.
- **DB Analyst.** Use the hidden prompt or process-only `DB_CONNECTION_STRING`. Only pseudonymous structural metadata is sent to AI. Original identifiers and optional aggregate profiles stay in the local reports.
- **Log Analyst.** Only predefined aggregate evidence goes to AI. Masked examples and source references remain local.
- **Support Docs Analyst.** Only approved sanitised excerpts and generated evidence IDs are eligible for AI review. Inspect `preview_batches` locally before `run`.
