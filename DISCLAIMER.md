# Disclaimer

## Not for direct production use

This toolkit is a set of sample tools for analysing a legacy application during a modernisation assessment. It is **not a product** and **must not be used directly in production**. Use it only in a test or analysis environment, against a copy of the application or a UAT instance, with test accounts and read-only database access.

## Security review required

Your internal security team must review the toolkit **before** you run it in your environment. The review should cover at least:

- **The source code and the executables built from it.** This includes the bundled third-party components: the decompilers, IEDriverServer, Playwright and the GitHub Copilot SDK runtime.
- **The data sent to the AI model, and where it is processed.** This includes source code, screen contents, database metadata, log events and document text.
- **Where credentials are kept and how they are handled.** This covers API keys, test account passwords and database connection strings.
- **The network access the tools need.** This includes the application, the database, log locations and the Azure OpenAI or API Management endpoint.
- **The output folders and how long they are kept.** Reports, screenshots and extracted evidence may contain confidential data.
- **Your organisation's policies.** For example data protection, data residency, AI use, application control and change management.

The safety measures in the tools reduce risk, but they do not replace this review. They include the UI Analyst's read-only mode, the database read-only checks, and masking of secrets and personal data in prompts. Adapt and harden the tools to your requirements before any wider use.

## Built for Microsoft services only

The toolkit was developed and tested only with Microsoft services and platforms:

- Azure OpenAI Service, called directly or through Azure API Management;
- the GitHub Copilot SDK agent runtime, used with your own Azure OpenAI deployment;
- Microsoft Edge, Internet Explorer 11 and Edge in Internet Explorer mode;
- Windows and Windows Server.

Other AI providers, gateways, browsers and operating systems are not supported or tested.

## No warranty or support

The software is provided "as is", without warranty of any kind, under the [MIT License](LICENSE). It is not an official Microsoft product and is not covered by Microsoft support agreements or service-level agreements. You are responsible for how you use it and for the results. Have qualified people validate every AI-generated finding before you rely on it.
