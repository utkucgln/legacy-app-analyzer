# AI UI Analyst

The AI UI Analyst is a multi-agent explorer for legacy web applications. For each business role it:

- signs in to the application (standard Edge, Edge in Internet Explorer mode, or Internet Explorer 11 on Windows Server 2012 R2);
- explores the screens safely and records the screens, fields, actions and navigation;
- checks which screens each role can and cannot reach;
- inventories every component (buttons, links, fields, lists, radio groups, grids, menus, paging, forms) with its properties, behaviour, validations and per-role availability, and derives the features each screen offers;
- produces a functional and UI design analysis for modernisation.

Before installing, read [PREREQUISITES.md](PREREQUISITES.md).

## Agents

| Agent | Responsibility |
|---|---|
| Login | Finds the login controls, or uses configured selectors, and signs each role in. |
| Planner / Navigator | Decide which menu item, link or tab to explore next, within a step and time budget per role. |
| Menu sweep (no AI) | When the Planner/Navigator have finished a role, opens every menu entry the role was shown but that was not opened yet, including entries of hover/drop-down menus and collapsed tree menus. See [Menu coverage](#menu-coverage). |
| Guard | The safety policy. In `read_only` mode it blocks any action that could change data. Arabic and English keywords are covered. |
| Screen Analyst | Describes each screen: business purpose, fields, validations shown, actions and module. |
| Judge / Comparator | Detect duplicate screens, compare what each role sees, and (with `browser.navigation = "urls"`) run the direct-URL access check per role. |
| Prober (optional) | In `probe` mode, submits invalid input to learn the validations. Use it only on a disposable test environment. |
| Component Analyst | Explains every component measured on a screen (functional role, purpose, behaviour, validations, dependencies, business data, target component) and lists the screen's features with the roles that have them. |
| Designer | Measures the UI and audits it: tokens, components, accessibility, usability and legacy technology. It maps the result to a target design system (default: Fluent UI React v9). |
| Reporter | Writes the HTML and Markdown reports, the CSV/JSON datasets and `facts.json`. |

There are two runtimes, set with `ai.runtime`:

- **`direct`** (default): built-in orchestrator; each agent makes structured calls to the Azure OpenAI deployment.
- **`copilot`**: the GitHub Copilot SDK agent runtime supervises each role and delegates to the sub-agents above through browser tools. Inference still goes to your Azure OpenAI deployment (BYOK). It uses more tokens than `direct`.

## Install

```powershell
cd ui-analysis-agent
.\install.ps1                         # IE mode engine
.\install.ps1 -WithEdgeEngine -WithCopilot   # optional extras
```

Offline installation: on a connected machine run `pip download ".[edge,copilot]" -d D:\wheels`, copy the folder across, then run `.\install.ps1 -Wheelhouse D:\wheels`.

Single executable folder (no Python on the target, for example the application server): `.\build_exe.ps1 [-WithEdgeEngine] [-WithCopilot]` produces `dist\ui-analyst\ui-analyst.exe`. It is a folder build, so nothing is unpacked to `%TEMP%`, which suits AppLocker/WDAC and antivirus on locked-down servers. It also stages `dist\ui-analyst\drivers\IEDriverServer.exe` (Win32). With `-WithCopilot` it stages the pinned Copilot runtime in `dist\ui-analyst\copilot-runtime`, which is found automatically. Copy the `dist\ui-analyst` folder to the VM. `..\build-release.ps1` builds all three packages into one release folder.

## Configure

1. Copy [examples/ui-agent.sample.json](examples/ui-agent.sample.json), or run `ui-analyst init my-app.json`.
2. Set the following:
   - `app.base_url`, `app.login_url`, `app.scope_prefixes`: the path prefixes the analyst may visit.
   - `roles`: user name, and the environment variable that holds the password, for each role.
   - Optional: `ai.endpoint` and `ai.model` (the Azure OpenAI endpoint and deployment name). If they are empty and the environment variables `AZURE_OPENAI_ENDPOINT` / `AZURE_OPENAI_DEPLOYMENT` are not set, `ui-analyst` asks for them when it starts.
   - `output_dir`.
3. Optional: `app.declared_paths_file` can point at the `actions.json` produced by the **Legacy Decompiler**. The planner uses the declared actions as hints; with `browser.navigation = "urls"` the access check also tries declared Struts actions that are not reachable from the menus.
4. Optional: `app.sample_values` lists valid identifiers for search screens, as lists per field. Example: `{"customer id": ["<valid id>"], "order number": ["<valid number>"]}`.
5. Optional: `app.modules` lists the application's functional areas, for example `["Customers", "Orders", "Administration"]`. Each screen is then classified into one of them, or `Other`. Leave it empty to let the analyst name the module of each screen itself.
6. If the sign-in is not found automatically, set the CSS selectors `login.username_selector`, `login.password_selector`, `login.submit_selector`, and optionally `login.success_text` (a text that appears only after a successful sign-in). Use `login.mode = "sso"` for single sign-on or Windows Integrated Authentication.

| Key | Default | Meaning |
|---|---|---|
| `browser.engine` | `ie` | `ie` = Edge IE mode (Selenium IEDriver), for pages that only work in Internet Explorer; `ie11` = the Internet Explorer 11 desktop browser (same driver), for Windows Server 2012 R2 and other machines without Edge, prepared with `ie11-setup.ps1`; `edge` = standard Edge (Playwright), with no driver and no administrator setup. Both IE engines keep the user's Compatibility View settings and record the document mode. |
| `app.start_paths` | `[]` | Extra paths relative to `app.base_url` (for example `"/reports/daily.do"`): given to the planner as entry hints; with `browser.navigation = "urls"` also tried in the access check, like the declared actions. |
| `browser.navigation` | `clicks` | `clicks`: every screen is reached by clicking, as a user does; the only URL the analyst opens is the entry point (sign-in page, and the landing page when it restarts from there). Required for **single-URL applications** (POST dispatch, script navigation, framesets), where opening a screen by URL would show the start page instead. Access per role comes from what each role reached by clicking. If the browser's Back lands on a "page expired / confirm form resubmission" page (POST navigation), the analyst returns to the landing page instead. `urls`: additionally opens screens by their URL: the direct-URL access check (finds screens hidden from a role's menu but open by URL), validation probing, and re-measuring screens; only for applications where each screen has its own URL. |
| `app.modules` | `[]` | Functional areas used to classify screens; empty means free classification. |
| `login.mode` | `form` | `form` (user name/password form), `sso` (already signed in by Windows/SSO) or `none`. |
| `browser.proxy` | `direct` | `direct`, `system`, or `host:port`. |
| `safety.mode` | `read_only` | `read_only`, `probe` or `full`. Use `full` only on disposable environments. |
| `limits.max_steps_per_role` / `max_minutes` / `max_llm_calls` | 150 / 240 / 2000 | Budgets per run. |
| `limits.max_replans` | 5 | How many times the Planner may add goals for a role when its goals run out. |
| `limits.menu_sweep_max_clicks` | 300 | Clicks per role for the menu sweep (0 turns it off). The sweep makes no model calls, except the analysis of newly found screens. |
| `safety.allow_menu_links` | `true` | Menu entries only open screens, so business words in their label (for example "Authorise queue", "Run reports", "Release holds") do not block them. Buttons, form submissions and links in data grids (record actions such as "Approve" on a row) still follow `safety.deny_words`. Set `false` to apply `deny_words` to menu entries too. |
| `safety.menu_deny_words` | sign-out words | Words that still block a menu entry (log out, sign off, exit ...). Words for deleting, removing, purging or terminating are always blocked. |
| `phases` | explore, access_check, components, design, report on | Turn phases on or off. `probe` is off by default. |
| `components.max_screens` / `max_components_per_screen` | 200 / 150 | Screens analysed by the Component Analyst, and components sent to it per screen (visible ones first). The measured inventory itself is not limited by these. |
| `components.max_output_tokens` | 12000 | Output budget of one component analysis call; raise it for screens with very many controls. |
| `design.target_design_system` | Fluent UI React v9 | Target of the UI component mapping (also used by the Component Analyst). |
| `ai.endpoint` / `ai.model` | prompt | Azure OpenAI endpoint, or API Management gateway URL + API URL suffix, and the deployment name. Precedence: environment variable, then config, then prompt. |
| `ai.api_style` | `v1` | `v1`: `{endpoint}/openai/v1/chat/completions`. `deployments`: `{endpoint}/openai/deployments/<model>/chat/completions?api-version=…`, the classic route used by most **API Management** imports. `base_url`: the endpoint is an OpenAI-compatible base URL, used as is. |
| `ai.api_version` | `2025-04-01-preview` | Used by `deployments` only. |
| `ai.auth_header` | `api-key` | Header that carries the key: `api-key`, `Ocp-Apim-Subscription-Key` (APIM default), or `Authorization` (sent as `Bearer <key>`). |
| `ai.headers` | `{}` | Extra non-secret headers for the gateway. |
| `ai.retry.max_wait_s` | 900 | How long one model call may keep waiting on HTTP 429 (provisioned/PTU deployment at 100%, or a TPM limit) before it is given up. Waits follow `retry-after-ms` / `retry-after`. |
| `ai.api_key_env` | `AZURE_OPENAI_API_KEY` | Environment variable that holds the API key or the APIM subscription key. The key is never read from the config. |
| `ai.copilot.wire_api` | `responses` | API used by the `copilot` runtime. Keep `responses` with reasoning models: they accept function tools only there. |
| `ai.copilot.cli_path` | auto | Path to a staged `copilot-runtime.exe`; found automatically next to the executable build. |

## Run

```powershell
$env:AZURE_OPENAI_API_KEY = '<Azure OpenAI key>'
$env:UIA_PWD_OPERATOR = '<operator password>'   # names come from roles.*.password_env
$env:UIA_PWD_APPROVER = '<approver password>'
.\.venv\Scripts\ui-analyst.exe check  --config my-app.json   # asks for endpoint/deployment if not configured; model, browser, login -> READY
.\.venv\Scripts\ui-analyst.exe run    --config my-app.json   # explore all roles by clicking, component analysis, report (direct-URL access check with navigation = urls)
.\.venv\Scripts\ui-analyst.exe components --config my-app.json   # (re)run the component and feature analysis only
.\.venv\Scripts\ui-analyst.exe design --config my-app.json   # UI design analysis of the explored screens
.\.venv\Scripts\ui-analyst.exe report --config my-app.json   # rebuild the report from state.json
```

Useful options:

- `run --resume` continues an interrupted run.
- `run --roles operator,approver` runs a subset of roles.
- `run --runtime copilot` overrides `ai.runtime` for this run.
- `design --redo` re-measures the screens and redoes the audits.
- `components --redo` redoes the AI component analysis; the measured inventory is kept.

### Component analysis

When a role first sees a screen, the analyst measures every component in the page and its frames, in all IE document modes (5, 7 and later) and in Edge. No AI is used for this step and nothing is clicked:

| Component | What is captured |
|---|---|
| Text fields, text areas, password, file | Label, name/id, type, required (attribute, `aria-required`, CSS class, or `*` next to the label), `maxlength`/`minlength`, `size`, `pattern`, `min`/`max`, placeholder, tooltip, read-only, disabled, default value (masked), upper-case or right alignment, access key, tab order |
| Lists (`select`, list box, multi-select) | All options (value and text, up to 200), selected option, prompt option (for example `-- Select --`), option groups, cascading behaviour |
| Radio groups, checkboxes | Group label, options and default, checked state |
| Buttons, links, clickable cells/images | Text, type, target, events, and what they do: submit form *x* (method, action) with its validations, confirmation text, pop-up or modal dialog URL, navigation, print, back, reset, background server calls |
| Data grids | Columns, numeric and sortable columns, row count, row selectors, editable columns, row actions (and what each does), totals row, sample row (masked), row-click behaviour |
| Menus, paging, lists, frames | Items, link targets, frame sources |
| Forms, hidden fields | Name, method, action, encoding, `onsubmit` validations; hidden field names (never values) |
| Page scripts | Functions called by each event, resolved transitively: required/length/numeric/format/range checks and the exact `alert`/`confirm` messages; handlers attached in script |

Each component is compared across roles: enabled, disabled, read-only, hidden or absent per role, plus menu items and grid row actions a role lacks. The Component Analyst then adds, per component, its functional role, purpose, behaviour, validations, dependencies, business data and the target design-system component, and lists the screen's features (user goals, components, roles, preconditions, business rules). This costs one model call per screen.

## Outputs (`output_dir`)

| File | Content |
|---|---|
| `report.html`, `report.md` | Functional UI analysis: screens per role and module, navigation, role matrix, blocked actions, coverage. |
| `screens.json`, `transitions.csv` | Screen inventory (fields, actions, purpose) and the navigation graph. |
| `role-matrix.csv`, `blocked-actions.csv` | Which role reaches which screen, and the actions the safety guard blocked. |
| `menu-coverage.csv` | Every menu entry each role was shown: opened or not, why not (blocked by the safety policy, not reached, not tried), the path from the landing page and the screen it opened. |
| `screenshots/<role>/` | One screenshot per distinct screen. |
| `components/component-report.html` | Feature catalogue, role differences, and per screen every component with properties, behaviour, validations and per-role availability. |
| `components/component-inventory.csv`, `.json` | One row per component (all measured properties, events, behaviour, validations, AI interpretation, one column per role). |
| `components/features.csv`, `validation-rules.csv`, `role-differences.csv` | Feature catalogue; validation rules with their source (attribute, script, AI); components that differ between roles. |
| `design/design-report.html` | Design system, components, design tokens, accessibility and usability issues, legacy technology, target mapping. |
| `design/*.csv`, `design/design-tokens.json` | Machine-readable design outputs. |
| `facts.json`, `design/facts.json`, `components/facts.json` | Evidence facts, which can be combined with the other packages' outputs. |
| `crawler-sessions.txt` | Session IDs used by the analyst, so its traffic can be excluded from server log analysis. |
| `state.json`, `llm-calls.jsonl`, `run.log` | Resumable state, model call log and run log. |

## Menu coverage

The Planner and Navigator decide what to open next, and may finish a role while some menu entries are still unopened. Several mechanisms make sure every screen in a role's menus is reached:

- **Menu entries are recognised.** A link counts as a menu entry when it is in a navigation container (a `nav` element, or a class or id such as menu, nav, sidebar or tab), in a hover/drop-down menu, or shown on two or more screens (the application frame: top menus, tree menus, menu frames). Links on the landing page are opened as well. Record actions in data grids, such as "Approve" on a row, are never menu entries.
- **Hidden menus.** Hover menus (opened by `onmouseover`), collapsed tree menus, image-map menus (`<area>`) and elements with `role="menuitem"`, `"tab"` or `"treeitem"` are recognised. The analyst opens the hover menu and clicks the entry with a script, so no mouse movement is needed.
- **Menu sweep.** When the AI-led exploration of a role ends, every menu entry the role was shown but has not opened is opened, without model calls. Entries that only appear after opening a sub-menu are reached by replaying the clicks from the landing page. If the sweep finds new screens, the Planner gets one more round to explore their sub-screens (searches, details).
- **Look-alike screens.** Tabs and reports that share the address, headings, fields and columns are told apart by the selected tab or highlighted menu entry (class `active`, `selected` or `current`, or `aria-selected` / `aria-current`).
- **Reasons are reported.** `report.html` has the sections *Why exploration ended* (per role: steps, screens, menu entries opened of those seen, sweep result), *Menu entries never opened* (with the reason) and *Screens reached from several menu entries* (screens that may really be several). An exploration interrupted by repeated browser or model errors continues on `--resume`.

If screens are still missing, check *Menu entries never opened* first:

- **Blocked by the safety policy:** the label holds a word from `safety.menu_deny_words`, or a destructive word. Remove the word from the list if the entry only navigates.
- **Not tried:** raise `limits.menu_sweep_max_clicks` or `limits.max_minutes`, then run with `--resume`.
- **Not reached:** the entry is only shown inside a pop-up window, or after a search; add `app.sample_values`.

Screens reached only through a search, a pop-up window or a right-click menu still depend on the AI-led exploration.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Edge IE mode did not start` | Check the IE mode policy, IE ESC (off for the account), Protected Mode consistency, the `FEATURE_BFCACHE` key and `browser.iedriver_path`. Make sure the session is interactive and not minimised. |
| `Internet Explorer 11 did not start` | Run `ie11-setup.ps1 -Machine` (administrator) and `ie11-setup.ps1` (analysis account), sign out and in, close all IE windows. `check` lists the setting that is still wrong. |
| Session start takes about 2 minutes | Keep `browser.proxy = "direct"`, or set an explicit `host:port`. |
| Blank screenshots | The RDP window was minimised. Keep it open, or use the console session. |
| HTTP 401 / HTTP 403 from the model | Check `AZURE_OPENAI_API_KEY`, the endpoint and the deployment name. The resource must allow key authentication, and its firewall must admit the VM (or use the private endpoint). Behind API Management, `ai.auth_header` must match the API's subscription key header, and the key is the APIM subscription key. |
| HTTP 404 `Resource not found` from API Management | Wrong `ai.endpoint` path or `ai.api_style`. `DeploymentNotFound` means the key was accepted but `ai.model` is wrong. |
| Copilot runtime: certificate error | It is Node.js-based and does not read the Windows certificate store. Export the gateway's root CA as PEM and set `NODE_EXTRA_CA_CERTS`. |
| Long pauses between roles with `engine = "edge"` | Edge can take 20–100 s to exit on busy or heavily scanned VMs (measured in the lab). This happens once per role switch, not per screen. |
| Unattended run stops with a configuration error about the endpoint | There is no console to prompt in; set `ai.endpoint` / `ai.model` or the `AZURE_OPENAI_ENDPOINT` / `AZURE_OPENAI_DEPLOYMENT` variables. |
| HTTP 429 | The deployment is at its limit (PTU at 100% utilisation, or a TPM quota). Calls wait as long as the response asks and retry; the run only slows down. `rate_limited_responses` / `rate_limit_wait_s` in `summary.json` show how much. |
| `still rate-limited (HTTP 429) after waiting …` | The deployment stayed saturated longer than `ai.retry.max_wait_s` (default 900 s) for one call. That call is given up (a screen analysis is retried later in the run and on `--resume`); add capacity, run outside peak hours or raise `ai.retry.max_wait_s`. |
| `STOPPED EARLY: the gateway's token quota is used up` | APIM `llm-token-limit` quota (HTTP 403) for the period is spent. The reports are written with what was collected; run `run --resume` after the quota resets or is raised. |
| Search screens are never reached | Add valid identifiers to `app.sample_values`. |
| Fewer screens than the users see | Open *Menu entries never opened* in `report.html` (or `menu-coverage.csv`). It lists every menu entry not opened, with the reason. See [Menu coverage](#menu-coverage). |
