# RELIANCE Edge remote dashboard deployment

## Correct Streamlit Community Cloud settings

- Repository: rmcool26/Reliance-Edge
- Branch: deploy/cloud-dashboard
- Main file path: app/cloud_dashboard.py
- Python: 3.12 (if selectable)

Do not deploy app/dashboard.py: it imports the local SQLite engine configuration and expects the local Windows .env/database.

## 1. Connect GitHub to Streamlit

1. Sign in at https://share.streamlit.io/ with GitHub.
2. If deployment says the code is not connected to a remote GitHub repository, click Connect to GitHub / Manage app permissions.
3. Authorize Streamlit Community Cloud for the account rmcool26 and grant access to repository Reliance-Edge. If using selected repositories only, explicitly select this repository.
4. Return to Create app and refresh the repository selector.

## 2. Create the app

Repository: rmcool26/Reliance-Edge
Branch: deploy/cloud-dashboard
Main file: app/cloud_dashboard.py

## 3. Supabase setup

1. Create a Supabase project.
2. Open SQL Editor and run supabase_schema.sql.
3. In Streamlit app Settings → Secrets, add:
   SUPABASE_URL = "https://YOUR_PROJECT.supabase.co"
   SUPABASE_ANON_KEY = "YOUR_SUPABASE_PUBLISHABLE_OR_ANON_KEY"
   DASHBOARD_PASSWORD = "choose-a-long-unique-password"

Do not put the Supabase service-role key in Streamlit secrets. The remote dashboard only needs the anon/publishable key for SELECT; RLS blocks anonymous writes.

## 4. Local engine writer setup

The local Windows engine needs the service-role secret to publish snapshots. Keep it only in C:\Reliance-Edge\.env. Never commit or paste it into GitHub/chat.

Add:
SUPABASE_URL=https://YOUR_PROJECT.supabase.co
SUPABASE_SERVICE_ROLE_KEY=YOUR_SUPABASE_SERVICE_ROLE_KEY

The engine sync code must be installed separately from the local overlay described in the release notes. Until it prints a successful sync message and rows appear in edge_latest_snapshots, the cloud dashboard will show “No snapshots have reached the cloud yet”.

## Security

- Keep the GitHub repository private (recommended).
- Never commit .env, Upstox token, service-role key, SQLite database, .venv or logs.
- Rotate any secret that was ever committed.
- Use only the anon/publishable key in the remote dashboard.
- The dashboard password protects the UI, but is not a substitute for RLS.
