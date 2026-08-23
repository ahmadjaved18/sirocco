-- v2: the account layer.
--
-- Forecast data stays public (anyone can read `predictions`, `alerts`, …);
-- everything in here belongs to exactly one user and is protected by row-level
-- security, so a signed-in user can only ever read or write their own rows —
-- enforced by Postgres, not by application code.
--
-- Run once against the project database:
--   psql "$SUPABASE_DB_URL" -f db/002_user_layer.sql
-- or paste into the Supabase SQL editor.

-- ---------------------------------------------------------------- profiles --
-- One row per user: how sensitive they are, and how they want to be told.
create table if not exists health_profiles (
    user_id       uuid primary key references auth.users (id) on delete cascade,
    -- 'general' | 'sensitive' | 'asthma' | 'child' | 'elderly' | 'custom'
    sensitivity   text        not null default 'sensitive',
    -- alert when a saved city's forecast crosses this AQI
    aqi_threshold integer     not null default 100 check (aqi_threshold between 20 and 500),
    email_alerts  boolean     not null default true,
    created_at    timestamptz not null default now(),
    updated_at    timestamptz not null default now()
);

-- --------------------------------------------------------- saved locations --
create table if not exists saved_locations (
    id         bigserial primary key,
    user_id    uuid        not null references auth.users (id) on delete cascade,
    city_id    text        not null,
    created_at timestamptz not null default now(),
    unique (user_id, city_id)
);

create index if not exists saved_locations_user_idx on saved_locations (user_id);

-- ------------------------------------------------------------ sent alerts --
-- What we have already emailed, so a user is warned once per episode rather
-- than every hour the forecast stays bad.
create table if not exists alerts_sent (
    id            bigserial primary key,
    user_id       uuid        not null references auth.users (id) on delete cascade,
    city_id       text        not null,
    peak_aqi      double precision not null,
    forecast_time timestamptz not null,
    sent_at       timestamptz not null default now()
);

create index if not exists alerts_sent_lookup_idx
    on alerts_sent (user_id, city_id, sent_at desc);

-- ---------------------------------------------------------------- security --
alter table health_profiles  enable row level security;
alter table saved_locations  enable row level security;
alter table alerts_sent      enable row level security;

-- Each policy compares the row's owner to the caller's JWT subject, so these
-- tables are unreadable to anyone else even with a valid anon key.
drop policy if exists "own profile" on health_profiles;
create policy "own profile" on health_profiles
    for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "own locations" on saved_locations;
create policy "own locations" on saved_locations
    for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

-- Alert history is written by the notifier (service role, which bypasses RLS)
-- and is read-only to the user it belongs to.
drop policy if exists "own alert history" on alerts_sent;
create policy "own alert history" on alerts_sent
    for select using (auth.uid() = user_id);

-- ------------------------------------------------------------- convenience --
-- Give every new sign-up a default profile, so the app never has to cope with a
-- user who has no settings yet.
create or replace function public.create_default_profile()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
    insert into public.health_profiles (user_id)
    values (new.id)
    on conflict (user_id) do nothing;
    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.create_default_profile();
