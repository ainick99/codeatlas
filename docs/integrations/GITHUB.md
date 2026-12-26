# GitHub integration: setup

CodeAtlas can import repositories directly from GitHub, keep a project in step with its default
branch, and show what a pull request's changes affect. It is optional: without it, ZIP uploads
work exactly as before. Design and threat analysis: [ADR-0020](../architecture/decisions/0020-github-app-integration.md)
and [threat model §4.10](../architecture/THREAT_MODEL.md).

Using it needs a **GitHub App** that you register yourself. Registering one is free. The keys it
gives you go into `.env` only: never into chat, `.env.example`, a commit or a screenshot.

## 1. Register the GitHub App

On GitHub: your profile picture → **Settings** → **Developer settings** → **GitHub Apps** →
**New GitHub App** (for an organization: the organization's **Settings** → **Developer settings**
→ **GitHub Apps**).

Below, `BASE` stands for `CODEATLAS_PUBLIC_BASE_URL` from `.env` (locally
`http://localhost:8090`).

| Field | Value |
|---|---|
| GitHub App name | Any free name, for example `CodeAtlas (your name)`. Its URL form is the *slug* |
| Homepage URL | `BASE` |
| Callback URL | `BASE/api/v1/github/callback`, exactly |
| Expire user authorization tokens | Leave checked |
| Request user authorization (OAuth) during installation | **Leave unchecked**: CodeAtlas starts linking itself |
| Enable Device Flow | Leave unchecked |
| Setup URL | Leave empty |
| Webhook: Active | Checked if GitHub can reach `BASE` over the internet (see step 4); otherwise unchecked |
| Webhook URL | `BASE/api/v1/github/webhooks` |
| Webhook secret | A random value you generate (step 2) |
| Repository permissions | **Contents: Read-only**, **Metadata: Read-only**, **Pull requests: Read-only**; everything else *No access* |
| Organization and account permissions | No access |
| Subscribe to events | **Push** and **Pull request** (they appear once the permissions above are set) |
| Where can this GitHub App be installed? | *Only on this account* is enough for yourself |

Create the app. On its settings page, note the **App ID**, the **Client ID** and the app's slug
(the last part of its public link, `https://github.com/apps/<slug>`). Then:

- **Client secrets** → **Generate a new client secret** and copy it straight into `.env` (step 3).
- **Private keys** → **Generate a private key**. GitHub downloads a `.pem` file. Keep it outside
  the repository folder, for example in a folder only you can read.

## 2. Generate the webhook secret

In PowerShell (it prints 64 random hexadecimal characters; enter the same value in the app's
**Webhook secret** field and in `.env`):

```powershell
$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); ($b | ForEach-Object { $_.ToString("x2") }) -join ""
```

## 3. Put the values in `.env`

Open `.env` (not `.env.example`) in an editor and fill in the six values; the placeholders are in
`.env.example`:

```dotenv
CODEATLAS_GITHUB_APP_ID=123456
CODEATLAS_GITHUB_APP_SLUG=your-app-slug
CODEATLAS_GITHUB_CLIENT_ID=Iv23...
CODEATLAS_GITHUB_CLIENT_SECRET=...
CODEATLAS_GITHUB_WEBHOOK_SECRET=...
CODEATLAS_GITHUB_PRIVATE_KEY=-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----
```

The private key must sit on one line, with each line break written as `\n`. This prints that
form of your downloaded key so you can paste it into `.env` yourself (replace the path):

```powershell
((Get-Content -Raw "D:\keys\codeatlas.private-key.pem").Trim() -replace "`r?`n", "\n")
```

Then restart the stack so the API and worker read the new settings:

```powershell
pnpm infra:down
```

```powershell
pnpm infra:up
```

## 4. Webhooks and local development

GitHub sends webhooks over the internet, so it can't reach `http://localhost`. Locally, either
leave the webhook inactive or forward it through a tunnel you trust (that's a third-party service:
your decision). Without webhooks everything still works on request: a project's GitHub card has
**Import the latest commit** and **Analyze** a pull request by number. With webhooks, pushes to
the default branch and opened or updated pull requests are imported automatically, and
uninstalling or suspending the app is noticed at once.

## 5. Use it

1. Open the workspace's **Settings** as an owner or admin. The GitHub card links to **Install on
   GitHub**: choose the account and the repositories the app may read.
2. Back in Settings, **Link GitHub**. GitHub asks you to authorize the app; CodeAtlas then links
   the installations you can access. Your GitHub user token is discarded straight away.
   Only repositories that *you* can access on GitHub are offered to the workspace, even if the app is
   installed on more. Link again after gaining access to others; an installation linked before
   Milestone 11 has to be linked again.
3. In a project, choose a repository and **Import from GitHub**. The latest commit on the default
   branch is downloaded as an archive and analyzed like an upload.
4. Pull requests appear in the project's GitHub card; each one shows its changed files and the
   files that depend on them.

## Revoking access

- **In GitHub:** uninstall the app (or remove repositories from it) in the account's
  **Settings** → **Applications** → **Installed GitHub Apps**. Imports stop at once.
- **In CodeAtlas:** **Unlink** in workspace Settings removes the link and every repository
  connection that uses it; earlier analyses stay in the projects' history.
- **Keys:** if a key, client secret or webhook secret may have leaked, generate a new one in the
  app's settings, delete the old one there, update `.env` and restart.

## What CodeAtlas stores and doesn't

Stored: installation IDs and account names, repository IDs and names, sync status, pull request
numbers, titles, authors, branches, head commits and changed file paths, and the imported
archives and their analyses, like uploads. Webhook deliveries are kept, reduced to the fields
needed, for 7 days.

Never stored or logged: installation tokens (requested per job, valid for an hour), user tokens,
the private key and secrets outside `.env`, or webhook bodies.
