import Link from 'next/link';
import { BILLING_HREF, quotaReason } from '@/lib/quota';

/** "See Billing" link for messages about the monthly AI token budget. */
export function BillingLink({ children = 'See Billing', className = '' }: { children?: React.ReactNode; className?: string }) {
  return (
    <Link
      href={BILLING_HREF}
      className={`underline underline-offset-2 text-zinc-800 hover:text-zinc-950 dark:text-zinc-200 dark:hover:text-white ${className}`}
    >
      {children}
    </Link>
  );
}

/**
 * Calm inline notice: an AI step was skipped because a monthly limit is used
 * up. `quotaKind` is the refusal's `details.kind` (defaults to the token budget).
 */
export function QuotaNotice({ what, quotaKind, onDismiss }: { what: string; quotaKind?: string; onDismiss?: () => void }) {
  return (
    <div
      role="status"
      className="flex items-start gap-3 rounded-lg bg-zinc-50 px-4 py-3 text-sm text-zinc-600 ring-1 ring-zinc-200 dark:bg-zinc-900 dark:text-zinc-400 dark:ring-zinc-800"
    >
      <span className="flex-1">
        {what} weren&apos;t generated: {quotaReason(quotaKind)}. <BillingLink />.
      </span>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="shrink-0 text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}
