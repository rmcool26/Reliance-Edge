create table if not exists public.edge_latest_snapshots (
  symbol text primary key,
  payload jsonb not null,
  updated_at timestamptz not null default now()
);

alter table public.edge_latest_snapshots enable row level security;

-- Remove the earlier example's permissive anon policy if that SQL was already run.
drop policy if exists "public can read edge snapshots" on public.edge_latest_snapshots;

-- The Streamlit server and local Windows engine use the service-role key server-side.
-- No anonymous read/write policy is created.
