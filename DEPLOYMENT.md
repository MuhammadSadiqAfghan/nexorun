# NexoRun deployment checklist

1. Provision a clean Linux VPS with Docker Engine and the Docker Compose plugin.
2. Point the root domain and wildcard subdomain (`*`) A records to the VPS IPv4 address. Open inbound TCP 80 and 443.
3. Copy `.env.example` to `.env`. Use unique random values for `APP_SECRET` (32+ characters) and `DB_PASSWORD` (at least 20 characters; use letters and digits so the PostgreSQL URL does not need special-character escaping).
4. Set `APP_ENV=production`, your real Telegram bot token, `WEBAPP_URL`, `PUBLIC_BASE_DOMAIN`, and a real ACME email address.
5. Create a Telegram bot with BotFather and configure its Mini App URL to `WEBAPP_URL`.
6. For real GitHub login, create a GitHub OAuth App. Set the callback URL to `https://YOUR_DOMAIN/api/github/callback`, then set the client ID and secret.
7. For crypto payments, configure a NOWPayments account, API key, IPN secret, success/cancel URLs and the IPN callback endpoint. Use provider sandbox/test funds first.
8. Review `SECURITY.md`, especially the Docker daemon socket and untrusted workload isolation notes.
9. Run `docker compose up --build -d` and verify `https://YOUR_DOMAIN/health`.
10. Open the Telegram Mini App and test first-login trial, GitHub import, a terminal workspace, project deployment, billing, ticket creation and the payment webhook in sandbox mode.

NexoRun is not automatically deployed by packaging this ZIP. You must provide the VPS, domain/DNS, bot token, GitHub OAuth credentials and payment credentials. The per-project disk limit is monitored by the billing worker; it is not a filesystem-enforced hard quota. The default Docker bridge network permits outbound access unless the VPS firewall or a dedicated egress proxy restricts it. Review and harden these settings before allowing arbitrary public workloads.
