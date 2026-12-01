-- Day Lab: zentraler Speicher (Projekt "speed-lab"). Zugriff nur über RPC mit langem geheimem Sync-Code.
create table if not exists public.daylab (
  code text primary key check (length(code) >= 24),
  data jsonb not null,
  updated_at timestamptz not null default now()
);
-- Kalender-Zwischenspeicher: wird NUR serverseitig befüllt (Edge Function / service role), App liest nur.
create table if not exists public.daylab_cal (
  code text primary key check (length(code) >= 24),
  events jsonb not null default '[]',
  fetched_at timestamptz not null default now()
);
alter table public.daylab enable row level security;
alter table public.daylab_cal enable row level security;
revoke all on public.daylab, public.daylab_cal from anon, authenticated;

create or replace function public.daylab_get(p_code text)
returns jsonb language sql security definer set search_path = public as $$
  select data from public.daylab where code = p_code;
$$;
create or replace function public.daylab_put(p_code text, p_data jsonb)
returns void language plpgsql security definer set search_path = public as $$
begin
  if length(p_code) < 24 then raise exception 'code too short'; end if;
  if octet_length(p_data::text) > 2000000 then raise exception 'data too large'; end if;
  insert into public.daylab(code, data, updated_at) values (p_code, p_data, now())
  on conflict (code) do update set data = excluded.data, updated_at = now();
end $$;
create or replace function public.daylab_cal_get(p_code text)
returns jsonb language sql security definer set search_path = public as $$
  select jsonb_build_object('events', events, 'fetched_at', fetched_at) from public.daylab_cal where code = p_code;
$$;
revoke all on function public.daylab_get(text), public.daylab_put(text, jsonb), public.daylab_cal_get(text) from public;
grant execute on function public.daylab_get(text), public.daylab_put(text, jsonb), public.daylab_cal_get(text) to anon;

-- Kalender-Abruf: geheime iCal-Adresse pro Sync-Code (nur serverseitig, nicht per RPC lesbar)
alter table public.daylab_cal add column if not exists ical_url text;
-- Befüllen: update public.daylab_cal set ical_url='<geheime iCal-Adresse>' where code='<Sync-Code>';
-- Edge Function: functions/daylab-cal/index.ts (verify_jwt=false, prüft den Sync-Code selbst)

-- Härtung (2026-11-17): Schreiben nur für registrierte Codes (Zeile in daylab_cal), nur JSON-Objekte; kein Zugriff für "authenticated"
create or replace function public.daylab_put(p_code text, p_data jsonb)
returns void language plpgsql security definer set search_path = public as $$
begin
  if p_code is null or length(p_code) < 24 or length(p_code) > 128 then raise exception 'code invalid'; end if;
  if not exists (select 1 from public.daylab_cal where code = p_code) then raise exception 'code unknown'; end if;
  if jsonb_typeof(p_data) <> 'object' then raise exception 'data must be object'; end if;
  if octet_length(p_data::text) > 2000000 then raise exception 'data too large'; end if;
  insert into public.daylab(code, data, updated_at) values (p_code, p_data, now())
  on conflict (code) do update set data = excluded.data, updated_at = now();
end $$;
revoke all on function public.daylab_get(text), public.daylab_put(text, jsonb), public.daylab_cal_get(text) from public, authenticated;
grant execute on function public.daylab_get(text), public.daylab_put(text, jsonb), public.daylab_cal_get(text) to anon;

-- Happy-100-Daten (Supplement-Stack, Trainingsplan) PRIVAT statt im öffentlichen Repo (2026-12-01)
create table if not exists public.daylab_ext (
  code text not null references public.daylab_cal(code) on delete cascade,
  kind text not null check (kind in ('supplement_stack','training')),
  data jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (code, kind)
);
alter table public.daylab_ext enable row level security;
revoke all on public.daylab_ext from anon, authenticated;
create or replace function public.daylab_ext_get(p_code text)
returns jsonb language sql security definer set search_path = public as $$
  select coalesce(jsonb_object_agg(kind, jsonb_build_object('data', data, 'updated_at', updated_at)), '{}'::jsonb)
  from public.daylab_ext where code = p_code;
$$;
create or replace function public.daylab_ext_put(p_code text, p_kind text, p_data jsonb)
returns void language plpgsql security definer set search_path = public as $$
begin
  if p_code is null or length(p_code) < 24 or length(p_code) > 128 then raise exception 'code invalid'; end if;
  if not exists (select 1 from public.daylab_cal where code = p_code) then raise exception 'code unknown'; end if;
  if p_kind not in ('supplement_stack','training') then raise exception 'kind invalid'; end if;
  if jsonb_typeof(p_data) <> 'object' then raise exception 'data must be object'; end if;
  if octet_length(p_data::text) > 1000000 then raise exception 'data too large'; end if;
  insert into public.daylab_ext(code, kind, data, updated_at) values (p_code, p_kind, p_data, now())
  on conflict (code, kind) do update set data = excluded.data, updated_at = now();
end $$;
revoke all on function public.daylab_ext_get(text), public.daylab_ext_put(text, text, jsonb) from public, authenticated;
grant execute on function public.daylab_ext_get(text), public.daylab_ext_put(text, text, jsonb) to anon;
