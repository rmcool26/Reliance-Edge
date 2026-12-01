create table if not exists public.edge_latest_snapshots (
  symbol text primary key,
  payload jsonb not null,
  updated_at timestamptz not null default now()
);

alter table public.edge_latest_snapshots enable row level security;

-- Read-only dashboard access through the Supabase anon/publishable key.
drop policy if exists "public can read edge snapshots" on public.edge_latest_snapshots;
create policy "public can read edge snapshots"
on public.edge_latest_snapshots
for select
to anon, authenticated
using (true);

-- No INSERT/UPDATE/DELETE policy is granted to anon or authenticated.
-- The local Windows engine uses the service-role secret for upserts.
