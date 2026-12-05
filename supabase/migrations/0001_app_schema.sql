-- LangGraph AI Assistant: app tables. The FastAPI backend connects as the database owner;
-- RLS is enabled with no policies so the public Data API (anon / authenticated keys) can't read them.
-- LangGraph's checkpoint tables are created by the server itself on first start (PostgresSaver.setup()).
create extension if not exists vector with schema extensions;

create table public.chats (
  id text primary key,
  user_id text not null,
  title text not null,
  mode text not null,
  model text not null,
  created_at double precision not null,
  updated_at double precision not null
);
create index chats_user_updated_idx on public.chats (user_id, updated_at desc);

create table public.usage (
  id bigint generated always as identity primary key,
  user_id text,
  kind text not null,
  chat_id text,
  model text not null,
  input_tokens integer not null,
  output_tokens integer not null,
  created_at double precision not null
);
create index usage_created_idx on public.usage (created_at);

create table public.news_summaries (
  id bigint generated always as identity primary key,
  frequency text not null check (frequency in ('daily', 'weekly', 'monthly')),
  markdown text not null,
  created_at double precision not null
);
create index news_frequency_created_idx on public.news_summaries (frequency, created_at desc);

create table public.doc_files (
  chat_id text not null references public.chats (id) on delete cascade,
  name text not null,
  storage_path text,
  created_at double precision not null,
  primary key (chat_id, name)
);

create table public.doc_chunks (
  id bigint generated always as identity primary key,
  chat_id text not null,
  file_name text not null,
  page integer,
  content text not null,
  embedding extensions.vector(1536) not null,
  foreign key (chat_id, file_name) references public.doc_files (chat_id, name) on delete cascade
);
create index doc_chunks_chat_idx on public.doc_chunks (chat_id);

alter table public.chats enable row level security;
alter table public.usage enable row level security;
alter table public.news_summaries enable row level security;
alter table public.doc_files enable row level security;
alter table public.doc_chunks enable row level security;

-- Private bucket for the original uploaded files (only the server's service key can read/write).
insert into storage.buckets (id, name, public, file_size_limit)
values ('documents', 'documents', false, 20971520)
on conflict (id) do nothing;
