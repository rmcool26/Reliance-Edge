# RELIANCE Edge — Streamlit Community Cloud deployment

## Important: use Community Cloud, not the local Deploy button

The Deploy control inside your local Streamlit app tries to identify a Git remote for the local folder. It does not deploy your local app by itself. Create the hosted app at https://share.streamlit.io/ and select this GitHub repository.

## Deployment settings

- Repository: rmcool26/Reliance-Edge
- Branch: deploy/cloud-dashboard
- Main file: app/cloud_dashboard.py
- Python: 3.12
- Dependencies: requirements.txt at repository root

Do not deploy app/dashboard.py. That is the Windows-local dashboard and reads the local SQLite database. The cloud viewer reads mirrored snapshots from Supabase.

## 1. Connect GitHub to Streamlit

1. Open https://share.streamlit.io/ and sign in with GitHub.
2. In GitHub account settings → Applications, ensure Streamlit Community Cloud is authorized for rmcool26/Reliance-Edge. If the app asks for repository access, grant it.
3. If your GitHub App installation uses selected repositories, explicitly add Reliance-Edge.
4. Return to Streamlit Community Cloud and refresh the repository list.

## 2. Configure Supabase

1. Create a project at https://supabase.com/.
2. Open SQL Editor and run supabase_schema.sql from this branch.
3. In Project Settings → API Keys, create two separate Secret keys (new keys begin sb_secret_): one for the local Windows publisher and one for the Streamlit server. These are highly privileged and bypass RLS. Keep them only in local .env and Streamlit app Secrets; never commit or expose them in browser code. If you only have the legacy service_role JWT, the code supports it too.

## 3. Configure Streamlit app Secrets

In Streamlit Community Cloud → app Settings → Secrets, add:

    SUPABASE_URL = "https://YOUR_PROJECT.supabase.co"
    SUPABASE_SECRET_KEY = "YOUR_STREAMLIT_SERVER_SECRET_KEY"
    DASHBOARD_PASSWORD = "CHOOSE_A_LONG_UNIQUE_PASSWORD"

This key is used only by the server-side Python process to SELECT snapshots. It is not sent to the browser. The dashboard password provides an additional login gate. For legacy JWT-based keys, use SUPABASE_SERVICE_ROLE_KEY instead.

## 4. Configure the Windows engine

In C:\Reliance-Edge\.env add:

    SUPABASE_URL=https://YOUR_PROJECT.supabase.co
    SUPABASE_SECRET_KEY=YOUR_LOCAL_ENGINE_SECRET_KEY

Do not upload .env. Restart the local engine. Each multi-stock cycle should print:

    [cloud-sync] mirrored 5 symbol snapshots

If sync fails, the local engine continues to work and prints a cloud-sync warning. Check the URL, key and SQL table if that happens.

## 5. Create the hosted app

At https://share.streamlit.io/ choose:

- Repository: rmcool26/Reliance-Edge
- Branch: deploy/cloud-dashboard
- Main file path: app/cloud_dashboard.py

Deploy. The remote dashboard includes the five-stock overview, each stock's agent analysis, option candidate, decision reasoning, news, risk and paper state. It cannot place broker orders.

## 6. Keep snapshots fresh

The Upstox market engine still runs on your Windows PC. Keep the PC online and engine running during market hours. The remote dashboard remains accessible if the PC stops, but it will show the last successful snapshots. It does not run the Upstox collector in Community Cloud.

## Security

- Never commit .env, Upstox tokens, the Supabase service-role key, SQLite data, .venv or logs.
- The repository may be made private after Streamlit is connected; keep Community Cloud repository access enabled.
- If a key was ever committed to GitHub, revoke and rotate it immediately.
\n## Supabase API key header compatibility\n\nThe integration supports the new `sb_secret_...` key format and legacy `service_role` JWT. New secret keys are sent as the `apikey` header only; the legacy JWT also uses `Authorization: Bearer`. Prefer the new format.\n