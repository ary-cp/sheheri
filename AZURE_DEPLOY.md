# Sheheri — Microsoft Azure Production Deployment Runbook

> **Recommended Best Architecture (Azure for Students — `Central India`):**
> - **Database:** Azure Database for PostgreSQL Flexible Server (`Standard_B1ms` — 12 months free on Student plan) with `postgis` & `pg_trgm`
> - **Backend API (`api.sheheri.in`):** Azure Container Apps (`apps/backend/Dockerfile`, Consumption plan, Port `8000`, `1` worker)
> - **Frontend (`app.sheheri.in` / `www.sheheri.in`):** Azure Container Apps (`apps/frontend/Dockerfile`, Port `3000`) **or** Vercel (Next.js zero-config free tier)
> - **Landing Page (`sheheri.in`):** Azure Static Web Apps (Free) or Vercel (`apps/landing/index.html`)
> - **Media Storage:** Cloudinary (already configured in `.env` — prevents image loss across container restarts)

---

## Step 1: Activate Azure for Students (No Credit Card)

1. Go to `https://azure.microsoft.com/en-in/free/students/`
2. Sign in with your IIT Jodhpur email (`b24bs1122@iitj.ac.in`) and verify student status.
3. Confirm `$100` credit + 12-month free services are active in **Azure Portal -> Subscriptions**.

---

## Step 2: Open Azure Cloud Shell (Zero Local CLI Install Needed)

In **Azure Portal (`https://portal.azure.com`)**, click the **`>_` (Cloud Shell)** icon in the top bar and select **Bash**. Run the commands below in order.

### 2A. Create Resource Group (`Central India`)
```bash
az group create --name sheheri-rg --location centralindia
```

### 2B. Create Azure PostgreSQL Flexible Server (`Standard_B1ms`)
Replace `<STRONG_DB_PASSWORD>` with a strong password (letters + numbers only so URL encoding isn't needed):
```bash
az postgres flexible-server create \
  --resource-group sheheri-rg \
  --name sheheri-pg-db \
  --location centralindia \
  --admin-user sheheriadmin \
  --admin-password "<STRONG_DB_PASSWORD>" \
  --sku-name Standard_B1ms \
  --tier Burstable \
  --version 16 \
  --storage-size 32 \
  --public-access 0.0.0.0
```
*(Note: `--public-access 0.0.0.0` enables "Allow public access from any Azure service". Temporarily add your Cloud Shell/laptop IP under **Networking** if running migrations externally, then remove your personal IP after migrating.)*

### 2C. Enable `POSTGIS` and `PG_TRGM` Extensions (Required!)
```bash
az postgres flexible-server parameter set \
  --resource-group sheheri-rg \
  --server-name sheheri-pg-db \
  --name azure.extensions \
  --value POSTGIS,PG_TRGM
```

Create the database `sheheri`:
```bash
az postgres flexible-server db create \
  --resource-group sheheri-rg \
  --server-name sheheri-pg-db \
  --database-name sheheri
```

### 2D. Run Database Migrations (`001`–`012`)
From your local machine (`D:\b475\sheheri\apps\backend`) or Cloud Shell (after temporarily allowing your IP in Azure Postgres Networking):
```bash
# PowerShell (set temporarily in current terminal only):
$env:ACTIVE_DB_TARGET="aiven"
$env:DATABASE_URL="postgresql+psycopg://sheheriadmin:<STRONG_DB_PASSWORD>@sheheri-pg-db.postgres.database.azure.com:5432/sheheri?sslmode=require"
$env:SESSION_SECRET="<YOUR_SESSION_SECRET>"
$env:ENCRYPTION_KEY="<YOUR_ENCRYPTION_KEY>"

.\.venv\Scripts\python.exe -m app.migrate
.\.venv\Scripts\python.exe -m app.migrate --apply
```
Verify `python -m app.migrate` prints zero pending migrations/gaps.

---

## Step 3: Deploy Backend (`apps/backend`) on Azure Container Apps

1. First commit and push your clean code (including `apps/backend/Dockerfile`) to `https://github.com/ary-cp/sheheri`.
2. In **Azure Cloud Shell (Bash)**, create the Container Apps environment + Container Registry and deploy directly from `apps/backend`:
```bash
az containerapp env create \
  --name sheheri-env \
  --resource-group sheheri-rg \
  --location centralindia

# Build & deploy backend from GitHub repo (clone once inside Cloud Shell):
git clone https://github.com/ary-cp/sheheri.git ~/sheheri-src
cd ~/sheheri-src/apps/backend

az containerapp up \
  --name sheheri-api \
  --resource-group sheheri-rg \
  --environment sheheri-env \
  --location centralindia \
  --source . \
  --ingress external \
  --target-port 8000
```

3. Set all production environment variables on `sheheri-api` (via **Azure Portal -> Container Apps -> `sheheri-api` -> Settings -> Secrets & Containers -> Environment variables**, or via CLI):
   - `ACTIVE_DB_TARGET` = `aiven` *(any non-`local`/`supabase` value uses `DATABASE_URL`)*
   - `DATABASE_URL` = `postgresql+psycopg://sheheriadmin:<PASS>@sheheri-pg-db.postgres.database.azure.com:5432/sheheri?sslmode=require`
   - `SESSION_SECRET` = *(same strong hex key)*
   - `ENCRYPTION_KEY` = *(Fernet key — never change after DMs are created)*
   - `FRONTEND_BASE_URL` = `https://www.sheheri.in` *(or your live frontend URL)*
   - `CORS_ORIGINS` = `https://www.sheheri.in,https://sheheri.in`
   - `AUTO_SEED_DEMO` = `false`
   - `COOKIE_SECURE` = `auto`
   - `TRUSTED_PROXY_HOPS` = `1`
   - `API_DOCS` = `auto`
   - `MODERATION_SWEEP_MINUTES` = `15`
   - `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`, `CLOUDINARY_FOLDER`
   - `GOOGLE_OAUTH_ENABLED` = `true`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`
   - `GOOGLE_REDIRECT_URI` = `https://api.sheheri.in/api/auth/google/callback`
   - `LEGAL_ENTITY_NAME`, `LEGAL_ADDRESS`, `GRIEVANCE_OFFICER_NAME`, `GRIEVANCE_EMAIL`

4. Test live health check:
   `https://<your-container-app-fqdn>/api/health` -> should return `200 OK`.

---

## Step 4: Deploy Frontend (`apps/frontend`)

### Option A (100% Pure Azure — Container App)
In Cloud Shell:
```bash
cd ~/sheheri-src/apps/frontend
az containerapp up \
  --name sheheri-web \
  --resource-group sheheri-rg \
  --environment sheheri-env \
  --location centralindia \
  --source . \
  --ingress external \
  --target-port 3000 \
  --build-env-vars NEXT_PUBLIC_API_BASE_URL=https://api.sheheri.in/api
```
*(Reminder: `NEXT_PUBLIC_API_BASE_URL` must be passed at **image build time**, because Next.js bakes `NEXT_PUBLIC_*` into client bundles.)*

### Option B (Fastest Next.js SSR — Vercel Free Tier + Azure Backend)
Deploy `apps/frontend` on Vercel (`Root Directory: apps/frontend`), set `NEXT_PUBLIC_API_BASE_URL=https://api.sheheri.in/api`, and point DNS to `api.sheheri.in` (Azure) + `www.sheheri.in` (Vercel).

---

## Step 5: Custom Domains, SSL & Google OAuth

1. **Custom Domains in Azure Container Apps (`Settings -> Custom domains`):**
   - Bind `api.sheheri.in` -> `sheheri-api` (add `CNAME` + `asuid.api` `TXT` verification record in your domain DNS, then enable **Managed Certificate** free SSL).
   - If hosting frontend on Azure, bind `www.sheheri.in` -> `sheheri-web` similarly.
2. **Google Cloud Console -> APIs & Services -> Credentials -> OAuth 2.0 Client:**
   - Add Authorized redirect URI:
     `https://api.sheheri.in/api/auth/google/callback`
3. **Final Smoke Check:**
   - Open `https://www.sheheri.in`
   - Verify `@iitj.ac.in` Google login sets `sheheri_session` cookie cleanly
   - Test creating a post, uploading a photo (Cloudinary), Explore map tiles, and `/privacy` + `/grievance` pages.
