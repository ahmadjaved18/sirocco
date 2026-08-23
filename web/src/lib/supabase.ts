import { createClient } from "@supabase/supabase-js";

/**
 * Server-only Supabase client (service role).
 *
 * We use the service key so the server can read our public forecast tables
 * without per-row policies. It must never reach the browser — only import this
 * from server components / route handlers, never from a "use client" file.
 */
export const supabaseAdmin = createClient(
  process.env.NEXT_PUBLIC_SUPABASE_URL!,
  process.env.SUPABASE_SERVICE_KEY!,
  { auth: { persistSession: false } },
);
