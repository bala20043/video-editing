-- FrameLab Phase 9 (Phases B-D): Cloud Schema, Strict RLS & Private Storage
-- Dedicated Supabase project: framelab-ai (rctwmscyomglapfwdfal, ap-south-1)
-- Safe to run once as a migration; uses idempotent guards where appropriate.

-- ---------------------------------------------------------------------------
-- 1. Core tables in public schema
-- ---------------------------------------------------------------------------

create table if not exists public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text not null default '',
  created_at timestamptz not null default now()
);

create table if not exists public.projects (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null check (char_length(trim(title)) between 1 and 160),
  description text not null default '',
  project_type text not null default 'ai_video'
    check (project_type in ('ai_video', 'reference_edit', 'auto_edit', 'multitrack')),
  status text not null default 'draft'
    check (status in ('draft', 'queued', 'processing', 'completed', 'failed', 'archived')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.project_assets (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  asset_type text not null
    check (asset_type in ('reference', 'source_video', 'source_image', 'source_audio', 'storyboard', 'narration', 'caption', 'manifest', 'generated_video', 'temp_render')),
  storage_path text not null check (char_length(trim(storage_path)) > 0),
  original_filename text not null check (char_length(trim(original_filename)) between 1 and 255),
  mime_type text not null check (char_length(trim(mime_type)) > 0),
  file_size bigint not null check (file_size >= 0),
  duration double precision check (duration is null or duration >= 0),
  created_at timestamptz not null default now()
);

create table if not exists public.generation_jobs (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  status text not null default 'queued'
    check (status in ('queued', 'processing', 'completed', 'failed', 'cancelled')),
  generation_settings jsonb not null default '{}'::jsonb,
  output_asset_id uuid references public.project_assets (id) on delete set null,
  error_message text,
  created_at timestamptz not null default now(),
  completed_at timestamptz
);

create table if not exists public.project_versions (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  version_number integer not null check (version_number >= 1),
  manifest_storage_path text not null check (char_length(trim(manifest_storage_path)) > 0),
  description text not null default '',
  created_at timestamptz not null default now(),
  unique (project_id, version_number)
);

-- Composite unique key supports strict parent-owner foreign-key verification below
create unique index if not exists projects_id_user_id_idx
  on public.projects (id, user_id);

-- Performance indexes for RLS and common queries
create index if not exists projects_user_id_idx on public.projects (user_id);
create index if not exists projects_user_updated_idx on public.projects (user_id, updated_at desc);
create index if not exists project_assets_project_id_idx on public.project_assets (project_id);
create index if not exists project_assets_user_id_idx on public.project_assets (user_id);
create index if not exists generation_jobs_project_id_idx on public.generation_jobs (project_id);
create index if not exists generation_jobs_user_id_idx on public.generation_jobs (user_id);
create index if not exists generation_jobs_output_asset_id_idx on public.generation_jobs (output_asset_id);
create index if not exists project_versions_project_id_idx on public.project_versions (project_id);
create index if not exists project_versions_user_id_idx on public.project_versions (user_id);

-- Enforce that child rows can never reference another user's project_id
alter table public.project_assets
  add constraint project_assets_project_owner_fk
  foreign key (project_id, user_id) references public.projects (id, user_id) on delete cascade;

alter table public.generation_jobs
  add constraint generation_jobs_project_owner_fk
  foreign key (project_id, user_id) references public.projects (id, user_id) on delete cascade;

alter table public.project_versions
  add constraint project_versions_project_owner_fk
  foreign key (project_id, user_id) references public.projects (id, user_id) on delete cascade;

-- ---------------------------------------------------------------------------
-- 2. Private helper schema for trigger functions (not exposed via Data API)
-- ---------------------------------------------------------------------------

create schema if not exists private;

revoke all on schema private from public, anon, authenticated;
grant usage on schema private to authenticated;

create or replace function private.set_updated_at()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists projects_set_updated_at on public.projects;
create trigger projects_set_updated_at
  before update on public.projects
  for each row
  execute function private.set_updated_at();

-- Auto-create profile row when a new auth user signs up
create or replace function private.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (id, display_name)
  values (
    new.id,
    coalesce(nullif(trim(new.raw_user_meta_data ->> 'display_name'), ''), split_part(coalesce(new.email, ''), '@', 1))
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

revoke execute on function private.handle_new_user() from public, anon, authenticated;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row
  execute function private.handle_new_user();

-- ---------------------------------------------------------------------------
-- 3. Strict Row Level Security (RLS) on every exposed table
-- ---------------------------------------------------------------------------

alter table public.profiles enable row level security;
alter table public.projects enable row level security;
alter table public.project_assets enable row level security;
alter table public.generation_jobs enable row level security;
alter table public.project_versions enable row level security;

-- Revoke anonymous access explicitly; only authenticated owners may access
revoke all on public.profiles, public.projects, public.project_assets, public.generation_jobs, public.project_versions from anon;
grant select, insert, update, delete on public.profiles, public.projects, public.project_assets, public.generation_jobs, public.project_versions to authenticated;

-- profiles
create policy "profiles_select_own"
  on public.profiles for select
  to authenticated
  using ((select auth.uid()) = id);

create policy "profiles_insert_own"
  on public.profiles for insert
  to authenticated
  with check ((select auth.uid()) = id);

create policy "profiles_update_own"
  on public.profiles for update
  to authenticated
  using ((select auth.uid()) = id)
  with check ((select auth.uid()) = id);

create policy "profiles_delete_own"
  on public.profiles for delete
  to authenticated
  using ((select auth.uid()) = id);

-- projects
create policy "projects_select_own"
  on public.projects for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "projects_insert_own"
  on public.projects for insert
  to authenticated
  with check ((select auth.uid()) = user_id);

create policy "projects_update_own"
  on public.projects for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

create policy "projects_delete_own"
  on public.projects for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- project_assets (verifies both row ownership and parent project ownership)
create policy "project_assets_select_own"
  on public.project_assets for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "project_assets_insert_own"
  on public.project_assets for insert
  to authenticated
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.projects p
      where p.id = project_id and p.user_id = (select auth.uid())
    )
  );

create policy "project_assets_update_own"
  on public.project_assets for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.projects p
      where p.id = project_id and p.user_id = (select auth.uid())
    )
  );

create policy "project_assets_delete_own"
  on public.project_assets for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- generation_jobs (verifies both row ownership and parent project ownership)
create policy "generation_jobs_select_own"
  on public.generation_jobs for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "generation_jobs_insert_own"
  on public.generation_jobs for insert
  to authenticated
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.projects p
      where p.id = project_id and p.user_id = (select auth.uid())
    )
  );

create policy "generation_jobs_update_own"
  on public.generation_jobs for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.projects p
      where p.id = project_id and p.user_id = (select auth.uid())
    )
  );

create policy "generation_jobs_delete_own"
  on public.generation_jobs for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- project_versions (verifies both row ownership and parent project ownership)
create policy "project_versions_select_own"
  on public.project_versions for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "project_versions_insert_own"
  on public.project_versions for insert
  to authenticated
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.projects p
      where p.id = project_id and p.user_id = (select auth.uid())
    )
  );

create policy "project_versions_update_own"
  on public.project_versions for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.projects p
      where p.id = project_id and p.user_id = (select auth.uid())
    )
  );

create policy "project_versions_delete_own"
  on public.project_versions for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- ---------------------------------------------------------------------------
-- 4. Five private Storage buckets & owner-scoped RLS policies
-- Path convention: {user_id}/{project_id}/{asset_id}/{filename}
-- ---------------------------------------------------------------------------

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values
  (
    'reference-files',
    'reference-files',
    false,
    52428800, -- 50 MB (Supabase free tier max upload limit per file)
    array['video/mp4', 'video/quicktime', 'video/webm', 'image/png', 'image/jpeg', 'image/webp']
  ),
  (
    'source-media',
    'source-media',
    false,
    52428800,
    array['video/mp4', 'video/quicktime', 'video/webm', 'image/png', 'image/jpeg', 'image/webp', 'audio/mpeg', 'audio/wav', 'audio/x-wav', 'audio/mp4']
  ),
  (
    'editable-projects',
    'editable-projects',
    false,
    52428800,
    array['application/json', 'text/plain', 'text/html', 'text/css', 'application/javascript', 'text/vtt', 'application/x-subrip', 'audio/mpeg', 'audio/wav', 'image/png', 'image/jpeg', 'image/webp']
  ),
  (
    'generated-videos',
    'generated-videos',
    false,
    52428800,
    array['video/mp4', 'video/webm', 'image/png', 'image/jpeg']
  ),
  (
    'temporary-renders',
    'temporary-renders',
    false,
    52428800,
    array['video/mp4', 'video/webm', 'audio/mpeg', 'audio/wav', 'image/png', 'image/jpeg', 'application/json', 'text/plain']
  )
on conflict (id) do update set
  public = false,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

-- Private storage ownership helper: checks folder[1] == auth.uid() AND folder[2] is a project owned by auth.uid()
create or replace function private.owns_storage_object(object_name text)
returns boolean
language plpgsql
stable
security invoker
set search_path = ''
as $$
declare
  parts text[];
  uid_text text;
  proj_uuid uuid;
begin
  uid_text := (select auth.uid())::text;
  if uid_text is null then
    return false;
  end if;

  parts := storage.foldername(object_name);
  -- Require path format: user_id/project_id/asset_id/filename
  if coalesce(array_length(parts, 1), 0) < 3 then
    return false;
  end if;

  if parts[1] <> uid_text then
    return false;
  end if;

  begin
    proj_uuid := parts[2]::uuid;
  exception when invalid_text_representation then
    return false;
  end;

  return exists (
    select 1
    from public.projects p
    where p.id = proj_uuid
      and p.user_id = (select auth.uid())
  );
end;
$$;

revoke execute on function private.owns_storage_object(text) from public, anon;
grant execute on function private.owns_storage_object(text) to authenticated;

drop policy if exists "framelab_storage_select_own" on storage.objects;
create policy "framelab_storage_select_own"
  on storage.objects for select
  to authenticated
  using (
    bucket_id in ('reference-files', 'source-media', 'editable-projects', 'generated-videos', 'temporary-renders')
    and private.owns_storage_object(name)
  );

drop policy if exists "framelab_storage_insert_own" on storage.objects;
create policy "framelab_storage_insert_own"
  on storage.objects for insert
  to authenticated
  with check (
    bucket_id in ('reference-files', 'source-media', 'editable-projects', 'generated-videos', 'temporary-renders')
    and private.owns_storage_object(name)
  );

drop policy if exists "framelab_storage_update_own" on storage.objects;
create policy "framelab_storage_update_own"
  on storage.objects for update
  to authenticated
  using (
    bucket_id in ('reference-files', 'source-media', 'editable-projects', 'generated-videos', 'temporary-renders')
    and private.owns_storage_object(name)
  )
  with check (
    bucket_id in ('reference-files', 'source-media', 'editable-projects', 'generated-videos', 'temporary-renders')
    and private.owns_storage_object(name)
  );

drop policy if exists "framelab_storage_delete_own" on storage.objects;
create policy "framelab_storage_delete_own"
  on storage.objects for delete
  to authenticated
  using (
    bucket_id in ('reference-files', 'source-media', 'editable-projects', 'generated-videos', 'temporary-renders')
    and private.owns_storage_object(name)
  );
