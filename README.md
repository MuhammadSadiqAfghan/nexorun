# NexoRun — Python Cloud Runner Platform

NexoRun is a Python-first Telegram Mini App platform for importing GitHub repositories, running isolated projects, opening per-project Linux terminals, tracking usage, selling plans, handling discounts and support tickets, and administering the service.

## Stack
- Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL
- Aiogram 3 Telegram launcher bot
- Docker SDK isolated project containers on one dedicated network per project; supported runtimes include Python, Node.js, Bun, PHP, Go, Ruby, Java/Maven, Gradle, Rust, .NET and static sites
- Real xterm.js terminal over WebSocket/PTY attached to each project container; standalone Linux workspaces include Bash, Git, Python, Node.js, PHP, Ruby, Go, Rust/Cargo and Java tools
- GitHub OAuth (optional, for private repositories and repository listing)
- Traefik reverse proxy for generated `project-slug.your-domain` HTTPS hostnames
- Static Mini App UI served by FastAPI (HTML/CSS/JavaScript; backend, billing, runner, bot, database and business logic are Python)

## Important honesty about runtime
This is a substantial, runnable implementation foundation. It is not a guarantee that arbitrary user code is safe or that your server is production-hardened. The runner intentionally uses Docker containers, a separate Docker network per project, non-root process identity, read-only container root filesystem, CPU/RAM/PID limits, dropped Linux capabilities, no-new-privileges and resource billing. Public launch still requires server-specific firewall/egress policy, DNS, TLS, monitoring, backup/restore, security review and real payment credentials.

## Quick start
1. Copy `.env.example` to `.env`.
2. Set `APP_SECRET` to a random 32+ character secret and `TELEGRAM_BOT_TOKEN` to the bot token.
3. Set `PUBLIC_BASE_DOMAIN` to a domain you control. Point `A` records for `*.<domain>` and `<domain>` at the server. The root hostname routes to the Mini App/API; each project gets its own isolated Docker network and Traefik HTTPS hostname.
4. Set `WEBAPP_URL=https://<domain>` and `BOT_USERNAME`.
5. Run `docker compose up --build -d`. Compose builds the dedicated terminal workspace image before the API starts.
6. Create a Telegram bot with BotFather, set its menu button / web app URL, and start the bot service.
7. Visit `/health` and open the Mini App through Telegram.

## Services
- `api`: FastAPI backend and static Mini App
- `worker`: usage metering and billing worker
- `bot`: Aiogram launcher bot
- `db`: PostgreSQL
- `redis`: Redis cache/coordination
- `traefik`: HTTPS router for deployed project containers

Deployed apps must listen on `0.0.0.0` at the configured internal port for Traefik to reach them.

## Authentication
All Mini App API calls require Telegram `initData` in the `X-Telegram-Init-Data` header. The backend validates Telegram's HMAC signature and freshness. Never trust browser-supplied `user_id`, `is_admin` or balance values. The configured admin ID is `6891242026` and is checked server-side on every admin route.

## Trial / wallet
On first verified login each user receives a 14-day trial and USD 5.00 starting credit. Billing is based on measured container CPU and RAM usage plus reserved project-source disk allocation, sampled by the worker. Disk usage is monitored at intervals rather than enforced as a kernel filesystem quota. All wallet changes are written to the ledger. This is not a fixed-price unlimited plan.

## GitHub
Public HTTPS GitHub repositories can be imported by URL. Repository inspection auto-detects Python, Node.js, Bun, PHP, Go, Ruby, Java/Maven, Rust/Cargo, .NET projects and static HTML sites. Dependency installation is attempted for supported manifest files before the configured start command runs. OAuth enables real account identity and lists repositories. OAuth tokens are encrypted at rest using a key derived from `APP_SECRET`. For private repository clone, the token is sent as a one-off Git HTTP extra header and is not embedded in the stored remote URL.

## Crypto payments
A NOWPayments integration is included. It remains disabled unless `NOWPAYMENTS_API_KEY`, `NOWPAYMENTS_IPN_SECRET` and `NOWPAYMENTS_API_URL` are configured. IPN HMAC validation is done server-side before a payment is marked paid. Test with provider sandbox mode before real funds.

## Admin
Admin Telegram ID: `6891242026`.
Support: `@sadiq_AFG1`.
Logo: configured to the supplied circular NexoRun image URL.
Provider: `محمدصادق افغان`.

## Security must-dos before public hosting
- Use HTTPS only and set exact allowed origins.
- Configure domain DNS and Traefik ACME email.
- Restrict Docker daemon/socket access to the runner service; never expose it over TCP.
- Apply host firewall and outbound network controls to project containers; block cloud metadata endpoints.
- Consider dedicated worker hosts for untrusted workloads. Containers share the host kernel; for stronger isolation use Kata Containers/Firecracker or separate VMs. Each project container is placed on a separate Docker network, with Traefik attached to that network for ingress.
- Add operational alerting, abuse detection, quotas, backups and recovery drills.
- Review privacy, cryptocurrency, tax and consumer rules for your operating location.

## Tests
Run `pytest` inside the API image or local virtual environment. `python -m compileall app` checks syntax.

## Standalone Linux terminal workspace
The Terminal tab can create a persistent `terminal` workspace without importing a repository. Compose builds `nexorun-terminal:local` with Bash, Git, Python, Node.js, PHP, Ruby, Go, Rust/Cargo, Java, common network/debug utilities and editors. The workspace runs as UID 10001 without root privileges. The Mini App uses xterm.js and connects over an authenticated WebSocket to a Docker PTY. A terminal workspace has no public HTTP route. Users can also open a shell inside any running project container.

## Python source layout
All platform services, API routes, database entities, migrations, billing, OAuth, deployment orchestration, usage worker and Telegram bot are Python. The Mini App files under `app/web/` are the browser UI assets required by Telegram Web Apps.

## Local checks
```bash
python -m compileall -q app migrations tests
python -m pytest -q
node --check app/web/app.js
```

## Branding and ownership
- Project name: **NexoRun**
- Provider: **محمدصادق افغان**
- Provider signature: configured through `PROVIDER_SIGNATURE`
- Primary administrator Telegram ID: `6891242026`
- Support: `@sadiq_AFG1`
- Bundled circular brand icon: `app/web/assets/nexorun-icon.png`
- Bundled full brand graphic: `app/web/assets/nexorun-brand.png`
- Original user logo reference: `https://ibb.co/BV2KQSdC`

## Run the automated checks
```bash
python -m compileall -q app migrations tests
python -m pytest -q
node --check app/web/app.js
```
