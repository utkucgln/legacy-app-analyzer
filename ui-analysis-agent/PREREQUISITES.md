# AI UI Analyst: prerequisites (Windows Server)

The AI UI Analyst runs on an **on-premises development / analysis VM**. It signs in to the legacy application through Microsoft Edge (Internet Explorer mode or standard Edge), explores the screens of each role, and calls your **existing Azure OpenAI deployment** with an API key. **Nothing is installed on the application VM.**

> **Running directly on the application server** (when it has a desktop and Edge, or Internet Explorer 11 on Windows Server 2012 R2) works with the executable build: `ui-analyst.exe` from `build_exe.ps1` or `..\build-release.ps1`. No Python is needed. Still point the analyst at the **UAT** URL. The Edge IE mode settings below need a local administrator once. If that is not possible, and the application renders in modern Edge, use `browser.engine = "edge"`, which needs no driver and no registry changes. Run the analyst when the server is not under business load; Edge plus the analyst use about 1–1.5 GB of RAM.

```mermaid
flowchart LR
  subgraph DEV["On-prem development / analysis VM (Windows Server)"]
    UA["ui-analyst<br/>Python 3.12 + Selenium"] --> EDGE["Microsoft Edge<br/>IE mode via IEDriverServer"]
  end
  EDGE -- "HTTP(S), test accounts" --> APP["Application VM<br/>legacy web app (UAT)"]
  UA -- "HTTPS 443, api-key" --> AOAI["Azure OpenAI<br/>existing deployment"]
```

## 1. Development / analysis VM

### Operating system and session

| Item | Requirement |
|---|---|
| OS | Windows Server 2016, 2019 or 2022, x64, **with Desktop Experience**, on-premises. Windows Server 2012 R2 with Internet Explorer 11: see [Windows Server 2012 R2](#windows-server-2012-r2-internet-explorer-11-browserengine--ie11). Server Core is not supported because a browser UI is required. |
| Size (guidance) | 4 vCPU, 16 GB RAM, 30 GB free disk. Screenshots use about 0.2–0.5 MB per screen. |
| Display | 1600×1000 or larger desktop resolution, with display scaling at 100%. |
| Interactive session | The analyst must run in an **interactive, signed-in desktop session**: the console or an RDP session that is **not minimised**. IEDriverServer cannot drive the browser from a Windows service, from session 0, or from a scheduled task set to "run whether user is logged on or not". Screenshots from a minimised RDP window are blank. |
| Account | A dedicated Windows account for the analysis. Local admin rights are needed only for installation and policy settings, not to run the analyst. |
| Long paths | Recommended: `HKLM\SYSTEM\CurrentControlSet\Control\FileSystem\LongPathsEnabled = 1`. |

### Software

| Software | Version / notes |
|---|---|
| Python | 3.12 x64 from python.org. Install for all users and include the `py` launcher. 3.11 is the minimum for the Copilot runtime. **Not needed** with the executable build. |
| Microsoft Edge | Stable channel, x64. The default path is `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`; set `browser.edge_path` if yours differs. |
| IEDriverServer | Selenium IEDriverServer 4.x, **Win32 build recommended** because typing is faster than with the x64 build. The executable build ships it in `drivers\IEDriverServer.exe`. Otherwise Selenium Manager downloads it automatically if github.com is reachable, or download it on a connected machine and set `browser.iedriver_path` (relative paths are resolved against the config file). |
| Optional: Playwright | Only for `browser.engine = "edge"` (modern pages). Install it with `install.ps1 -WithEdgeEngine`. It uses the installed Edge (`channel=msedge`), so no browser download is needed. |
| Optional: GitHub Copilot SDK runtime | Only for `ai.runtime = "copilot"`. Install it with `install.ps1 -WithCopilot`, which downloads `copilot-runtime.exe` from GitHub. Offline alternative: stage the runtime with `build_exe.ps1 -WithCopilot` and set `ai.copilot.cli_path`. |

### Edge Internet Explorer mode (`browser.engine = "ie"`)

Apply these settings by Group Policy, or locally with an administrator account:

1. **Enable IE mode.** Set the Microsoft Edge policy *Configure Internet Explorer integration* to **Internet Explorer mode** (`HKLM\SOFTWARE\Policies\Microsoft\Edge\InternetExplorerIntegrationLevel = 1`, DWORD).
2. **Internet Explorer Enhanced Security Configuration (IE ESC).** This is on by default on Windows Server. Turn it **off for the analysis account** (Server Manager → Local Server → IE Enhanced Security Configuration → Users: Off). Alternatively, add the application URL to the *Trusted sites* zone. Otherwise pages and scripts are blocked inside IE mode.
3. **Protected Mode.** Use the same Protected Mode setting (all on or all off) for the Internet, Local intranet, Trusted sites and Restricted sites zones (Internet Options → Security). If policy prevents this, set `browser.ignore_protected_mode_settings = true` and confirm the result with `ui-analyst check`.
4. **IEDriver registry key.** This lets the driver keep its connection to the browser it starts. Create `HKLM\SOFTWARE\Wow6432Node\Microsoft\Internet Explorer\Main\FeatureControl\FEATURE_BFCACHE` with the DWORD value `iexplore.exe = 0`. Also create the same key without `Wow6432Node` if you use the x64 driver.
5. **Proxy.** By default the analyst opens the application **without a proxy** (`browser.proxy = "direct"`). Proxy auto-detection stalled session start by about 2 minutes in testing. If the application is reachable only through a proxy, set `browser.proxy` to `"host:port"` or to `"system"`.
6. **Pop-ups and downloads.** Allow pop-ups for the application URL. The analyst never downloads files.

### Windows Server 2012 R2: Internet Explorer 11 (`browser.engine = "ie11"`)

Windows Server 2012 R2 has Internet Explorer 11 but no Edge. The `ie11` engine drives the IE 11 desktop browser through the same IEDriverServer.

| Item | Requirement |
|---|---|
| OS | Windows Server 2012 **R2** x64 with a GUI and the Universal C Runtime update **KB2999226** (normally present on patched servers). Plain Windows Server 2012 is not supported by Python 3.12. |
| Runtime | `ai.runtime = "direct"`. The Copilot runtime (Node.js) needs Windows 10 / Server 2016; `check` reports it. |
| Engine | `browser.engine = "ie11"`. Playwright (`edge`) and Edge IE mode (`ie`) are not available. |
| PowerShell | 4.0 is sufficient for `ie11-setup.ps1` and the commands in the guides. |
| Certificates | The model calls trust the Windows store **plus** the public roots bundled with the analyst (`certifi`), because unpatched servers can lack newer roots. An internal gateway CA must be in the Windows store. |

Settings (the script `ie11-setup.ps1` applies all of them; `-WhatIf` lists them first):

1. **IEDriver key and IE ESC (administrator, once):** `.\ie11-setup.ps1 -Machine` creates `FEATURE_BFCACHE\iexplore.exe = 0` (32- and 64-bit keys), turns IE Enhanced Security Configuration off for administrators and users, and suppresses the IE 11 first-run dialog. Accounts that are signed in must sign out and in again.
2. **Per analysis account (no administrator):** `.\ie11-setup.ps1 [-ProtectedMode Off|On] [-IntranetSite <host>]` sets the same Protected Mode in the four zones, turns Enhanced Protected Mode off and sets zoom to 100%. `-IntranetSite` maps the application host to the Local intranet zone.
3. **Compatibility View is not changed.** If *Display intranet sites in Compatibility View* is selected, intranet pages render in IE 7 document mode, as users see them. `check` prints the setting and, after each login, the document mode (for example `ok (IE document mode 7)`); the design report records it per screen. The analyst's page scripts work in quirks mode (5), IE 7 mode and later (tested). Framesets are supported: each content frame page is recorded as its own screen (with `browser.navigation = "urls"`, the access check opens that page directly). For the analysis to match the users' experience, the application host must be in the same zone as on the users' PCs (normally Local intranet; use `-IntranetSite`).
4. Group Policy values for these settings take precedence over the script. `check` reads the effective values and prints `ok`, `WARN` or `FAIL` for each.

### Network (outbound from the development VM)

| Destination | Port | Purpose |
|---|---|---|
| Application URL (UAT) | 80/443, or the application port | Browser sessions |
| Azure OpenAI endpoint, for example `<resource>.openai.azure.com`, or the **API Management gateway** (`<apim>.azure-api.net` or its custom domain) | 443 | Model calls (public endpoint, or a private endpoint over ExpressRoute / VPN) |
| `pypi.org`, `files.pythonhosted.org` (or an internal mirror) | 443 | Installation only |
| `github.com`, `objects.githubusercontent.com` | 443 | Installation only: Selenium Manager driver download and the Copilot runtime download. Not needed when both are staged. |

- **Reaching Azure from on-premises.** If the Azure OpenAI resource restricts network access, either allow the VM's outbound public IP in the resource firewall, or use the resource's private endpoint. With a private endpoint, the on-prem DNS must resolve `<resource>.openai.azure.com` to the private IP (conditional forwarder for `privatelink.openai.azure.com`).
- **Proxy.** If outbound traffic must use a proxy, set `HTTPS_PROXY` (and `NO_PROXY` for the application host) in the environment that runs `ui-analyst`.
- **TLS inspection.** If traffic is TLS-inspected, add the corporate root CA to the Windows certificate store; Python uses that store for the model calls. The Copilot runtime (`ai.runtime = "copilot"`) is Node.js-based and does not read that store: also export the CA as PEM and set `NODE_EXTRA_CA_CERTS`. `ui-analyst check` confirms the connection; with `ai.runtime = "copilot"` it also tests the Copilot runtime's own HTTPS call, including one tool call.

### Azure OpenAI behind API Management

| Setting | Value |
|---|---|
| `ai.endpoint` | Gateway URL + API URL suffix, for example `https://apim-contoso.azure-api.net/aoai` (a trailing `/openai` is accepted). |
| `ai.api_style` | `deployments` for the classic route `/openai/deployments/<name>/chat/completions?api-version=…` (the usual APIM import). `v1` for *Azure OpenAI v1* compatibility. `base_url` for an OpenAI-compatible base URL used as is. |
| `ai.auth_header` | The API's subscription key header: often `api-key` for Azure OpenAI APIs, otherwise the APIM default `Ocp-Apim-Subscription-Key`. |
| Key | The **APIM subscription key**, in `AZURE_OPENAI_API_KEY`. No Windows or Azure CLI token is ever sent to the gateway. |
| Operations | `POST /deployments/{id}/chat/completions` (direct runtime, with JSON-schema output and image input). `POST /responses` as well for `ai.runtime = "copilot"`. |
| Policies | Request-size limits must admit screenshots: about 0.2–1 MB of base64 per screen analysis call. Token-limit policies return 429, which is waited out; a token-quota policy returns 403 when spent, which stops the run cleanly (resumable). |

## 2. Application VM (the legacy application)

**No software is installed on the application VM.** The analyst behaves like a browser user. Prepare the following:

| Item | Requirement |
|---|---|
| Environment | A **non-production** instance (UAT or SIT) with production-like reference data and masked personal data. Do not point the analyst at production. |
| Test accounts | One account per role to analyse (for example operator, approver, supervisor, admin). Each account must have exactly the access of that role, and should not be used by people during a run, because parallel sessions can log each other out. The accounts must have no MFA prompt and no CAPTCHA. For single sign-on (SSO) or Windows Integrated Authentication, use `login.mode = "sso"` and run once per role under that role's Windows account. |
| Passwords | Stored outside the configuration, in the environment variables named by `roles.<role>.password_env`. Set them in the session that runs the analyst, for example `$env:UIA_PWD_OPERATOR = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'operator password'))).Password`. Do not write passwords into files. |
| Account lockout | Confirm the lockout threshold. `ui-analyst check` signs in once per role. |
| Test data | Enter in `app.sample_values` a few valid identifiers (customer numbers, order or contract numbers) that the search screens accept. Without them, enquiry screens behind a search cannot be reached. |
| Firewall | Allow the development VM to reach the application host and port. |
| Optional | A copy of the application server access logs for the analysis window, if the team wants to correlate the analyst's sessions (`crawler-sessions.txt` lists their session IDs). |

The default safety mode `read_only` blocks buttons and links that change data: approve, save, submit, delete, pay, and so on, with English and Arabic keywords. `probe` mode submits forms with invalid inputs to learn validations. Use `probe` only on a disposable test environment, and only with the application owner's agreement.

## 3. Azure OpenAI (existing resource)

No Azure provisioning, Azure CLI or Entra ID sign-in is needed. You provide three values from your existing Azure OpenAI resource (or the APIM API in front of it):

| Value | Where it goes |
|---|---|
| **Endpoint**, for example `https://<resource>.openai.azure.com` | `ai.endpoint` in the config, or the environment variable `AZURE_OPENAI_ENDPOINT`. If neither is set, `ui-analyst` **asks for it** when it starts. |
| **Deployment name** | `ai.model`, or `AZURE_OPENAI_DEPLOYMENT`. Asked for at start if missing. |
| **API key** | Only in the environment variable `AZURE_OPENAI_API_KEY` (name configurable with `ai.api_key_env`). Never in the config file. |

| Item | Requirement |
|---|---|
| Deployment capabilities | A chat model that supports **structured outputs (JSON schema)** and **image input**, which the screen analysis and design audit use. For `ai.runtime = "copilot"` it must also support the **Responses API** on `/openai/v1/`. |
| Key authentication | The resource must allow API-key (local) authentication. If `disableLocalAuth` is set on the resource, key calls return HTTP 401/403. |
| API key handling | Set the key in the session that runs the analyst, for example `$env:AZURE_OPENAI_API_KEY = (New-Object Net.NetworkCredential('', (Read-Host -AsSecureString 'API key'))).Password`. A persistent user variable (`setx`) is stored unencrypted in the user's registry profile; use it only if your policy allows. Rotate the key at the end of the engagement. |
| Quota | About 45K tokens per screen with the Copilot runtime, less with `direct`. Plan the tokens-per-minute (TPM) quota or PTU capacity accordingly. HTTP 429 (including provisioned/PTU deployments at 100% utilisation) is waited out as the response instructs (`retry-after-ms` / `retry-after`), up to `ai.retry.max_wait_s` per call. |
| Data handling | Page text, form structure and screenshots of the UAT application are sent to your Azure OpenAI deployment. Fields that look like card numbers or secrets are masked in prompts (`safety.mask_patterns_in_prompts`). The deployment's region and data zone determine data residency. |
| GitHub | No GitHub sign-in is used. The Copilot runtime sends inference to your deployment (bring your own key, BYOK), and runtime telemetry is disabled by default. Review the GitHub Copilot SDK terms with your account team before you use it in production. |

## 4. Readiness checklist

- [ ] Windows Server with Desktop Experience. Interactive session available.
- [ ] Python 3.12 x64 and `install.ps1` completed, **or** the `ui-analyst.exe` folder copied.
- [ ] Edge installed. For `engine = "ie"` (administrator, once): IE mode policy set, IE ESC off for the analysis account, Protected Mode consistent, `FEATURE_BFCACHE` key created. Not needed for `engine = "edge"`.
- [ ] Windows Server 2012 R2 only: KB2999226 installed, `engine = "ie11"`, `ai.runtime = "direct"`, `ie11-setup.ps1 -Machine` (administrator) and `ie11-setup.ps1` (analysis account) done.
- [ ] IEDriverServer reachable (shipped in `drivers\`, Selenium Manager, or `browser.iedriver_path`).
- [ ] Azure OpenAI endpoint or APIM gateway reachable from the VM (firewall or private endpoint, DNS, proxy). Deployment name, `api_style` and `auth_header` known. Key in `AZURE_OPENAI_API_KEY`.
- [ ] UAT URL reachable. Test accounts per role. Passwords in environment variables.
- [ ] `ui-analyst check --config <config>.json` prints **READY**.
