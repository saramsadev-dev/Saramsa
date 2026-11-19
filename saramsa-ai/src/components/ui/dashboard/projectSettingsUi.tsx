export const h2 = 'text-[15px] font-medium text-zinc-900 dark:text-zinc-50';

export const row = 'flex items-center gap-4 border-t border-zinc-200 py-3.5 dark:border-zinc-800/80';

export const btn =
  'inline-flex h-8 shrink-0 items-center rounded-lg px-3 text-[13px] text-zinc-800 ring-1 ring-zinc-300 ring-inset transition ' +
  'hover:bg-zinc-100 disabled:opacity-50 disabled:hover:bg-transparent dark:text-zinc-200 dark:ring-zinc-700 dark:hover:bg-zinc-900';

export const inputClass =
  'w-full min-w-0 rounded-lg border border-zinc-200 bg-white px-3 text-sm text-zinc-800 placeholder-zinc-400 outline-none transition ' +
  'focus:border-zinc-300 focus:shadow-[0_0_0_3px_rgba(249,115,22,.15)] read-only:focus:shadow-none ' +
  'dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder-zinc-600 dark:focus:border-zinc-700';

export const panelClass =
  'z-50 rounded-xl border border-zinc-200 bg-white p-1.5 shadow-lg dark:border-zinc-800 dark:bg-[#141416] dark:shadow-[0_20px_50px_-12px_rgba(0,0,0,.8)]';

export const menuItem =
  'flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-[13px] text-zinc-700 transition hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800/70';

export function ErrorLine({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p role="alert" className="mt-3 text-sm text-red-600 dark:text-red-400">
      {error}
    </p>
  );
}
