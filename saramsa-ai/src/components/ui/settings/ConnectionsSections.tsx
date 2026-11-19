'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { cn } from '@/components/ui/utils';
import { TRACKER_ORDER, TRACKERS } from '@/components/projects/trackers';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import { useAuth } from '@/lib/useAuth';
import type { AppDispatch, RootState } from '@/store/store';
import {
  deleteIntegrationAccount,
  fetchIntegrationAccounts,
  testIntegrationConnection,
  type IntegrationAccount,
} from '@/store/features/integrations/integrationsSlice';
import { menuItem, menuPanel } from '../nav/menu';
import { Row, SectionTitle, btn, btnDangerSolid, errorText, okText, popover, subText } from './ui';

// `slack_error` codes of the Slack OAuth callback redirect.
const SLACK_ERROR_MESSAGES: Record<string, string> = {
  invalid_state: 'The Slack sign-in link expired or was already used. Try connecting again.',
  access_denied: 'Slack access was cancelled.',
  forbidden: 'Only workspace owners and admins can connect Slack.',
  oauth_failed: 'Slack could not complete the connection. Try again.',
  not_configured: 'Slack is not configured on this server.',
};

/** "acme.atlassian.net (Jira)" -> "acme.atlassian.net" */
const accountLabel = (account: IntegrationAccount) => account.displayName.replace(/\s*\([^()]*\)$/, '');

/** Browser URL of the connected account, when the config names one. */
function accountUrl(account: IntegrationAccount): string | null {
  if (account.provider === 'azure' && account.config?.organization) return `https://dev.azure.com/${account.config.organization}`;
  if (account.provider === 'jira' && account.config?.domain) return `https://${account.config.domain}`;
  return null;
}

function useAccounts() {
  const dispatch = useDispatch<AppDispatch>();
  const { accounts, loading, error } = useSelector((state: RootState) => state.integrations);
  const { activeWorkspace } = useAuth();
  const canManage = activeWorkspace?.role === 'owner' || activeWorkspace?.role === 'admin';
  useEffect(() => {
    dispatch(fetchIntegrationAccounts());
  }, [dispatch]);
  return { dispatch, accounts, loading, error, canManage };
}

function Logo({ src, className }: { src: string; className?: string }) {
  // eslint-disable-next-line @next/next/no-img-element -- static brand SVG
  return <img src={src} alt="" className={cn('h-6 w-6 shrink-0', className)} />;
}

function ConnectionRow({
  logo,
  logoClass,
  name,
  account,
  children,
}: {
  logo: string;
  logoClass?: string;
  name: string;
  account?: IntegrationAccount;
  children?: React.ReactNode;
}) {
  return (
    <Row className="flex-nowrap">
      <Logo src={logo} className={logoClass} />
      <div className="min-w-0 flex-1">
        <div className="text-sm text-zinc-900 dark:text-zinc-100">{name}</div>
        {account && <div className={cn(subText, 'truncate')}>{accountLabel(account)}</div>}
      </div>
      {account && <span className={okText}>Connected</span>}
      {children}
    </Row>
  );
}

/** Inline "are you sure" for removing a connection, anchored to the button that opened it. */
function DisconnectConfirm({
  anchorRef,
  account,
  name,
  note,
  onClose,
}: {
  anchorRef: React.RefObject<HTMLButtonElement | null>;
  account: IntegrationAccount;
  name: string;
  note?: string;
  onClose: () => void;
}) {
  const dispatch = useDispatch<AppDispatch>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await dispatch(deleteIntegrationAccount(account.id)).unwrap();
      onClose();
    } catch (err: any) {
      setError(typeof err === 'string' ? err : err?.message || 'Could not disconnect. Try again.');
      setBusy(false);
    }
  };

  return (
    <FloatingPanel anchorRef={anchorRef} onClose={onClose} role="alertdialog" aria-label={`Disconnect ${name}?`} className={cn(popover, 'w-72')}>
      <p className="text-sm font-medium text-zinc-900 dark:text-zinc-100">Disconnect {name}?</p>
      {note && <p className="mt-1 text-xs text-zinc-500">{note}</p>}
      {error && (
        <p role="alert" className={cn(errorText, 'mt-2 text-xs')}>
          {error}
        </p>
      )}
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" onClick={onClose} className={btn}>
          Cancel
        </button>
        <button type="button" onClick={confirm} disabled={busy} className={btnDangerSolid}>
          {busy ? 'Disconnecting…' : 'Disconnect'}
        </button>
      </div>
    </FloatingPanel>
  );
}

export function FeedbackSourcesSection() {
  const { accounts, loading, error, canManage } = useAccounts();
  const slack = accounts.find((a) => (a.provider as string) === 'slack');
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const disconnectRef = useRef<HTMLButtonElement | null>(null);
  const closeConfirm = useCallback(() => setConfirming(false), []);

  // The Slack install callback returns to /settings?slack_connected=true or ?slack_error=<code>.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('slack_connected') === 'true') {
      setMessage({ ok: true, text: 'Slack connected.' });
    } else if (params.get('slack_error')) {
      const code = params.get('slack_error') || '';
      setMessage({ ok: false, text: SLACK_ERROR_MESSAGES[code] ?? `Slack connection failed (${code}).` });
    } else {
      return;
    }
    window.history.replaceState({}, '', `${window.location.pathname}?tab=sources`);
  }, []);

  const connect = async () => {
    setConnecting(true);
    setMessage(null);
    try {
      const res = await apiRequest('get', endpoints.integrations.slackOauthStart());
      const url = res.data?.authorizeUrl;
      if (!url) throw new Error('Failed to get OAuth URL from server');
      window.location.href = url;
    } catch (err) {
      setMessage({ ok: false, text: getApiErrorMessage(err, 'Failed to start Slack connection') });
      setConnecting(false);
    }
  };

  return (
    <div>
      <SectionTitle>Feedback sources</SectionTitle>
      <div className="mt-6">
        <ConnectionRow logo="/integrations/slack.svg" name="Slack" account={slack}>
          {canManage &&
            !loading &&
            (slack ? (
              <button ref={disconnectRef} type="button" onClick={() => setConfirming((v) => !v)} aria-expanded={confirming} className={btn}>
                Disconnect
              </button>
            ) : (
              <button type="button" onClick={connect} disabled={connecting} className={btn}>
                {connecting ? 'Connecting…' : 'Connect'}
              </button>
            ))}
        </ConnectionRow>
      </div>
      {message && (
        <p role="status" className={cn('mt-3 text-[13px]', message.ok ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400')}>
          {message.text}
        </p>
      )}
      {error && <p className={cn(errorText, 'mt-3')}>{error}</p>}
      {confirming && slack && <DisconnectConfirm
          anchorRef={disconnectRef}
          account={slack}
          name="Slack"
          note="Channels linked to projects are removed from them."
          onClose={closeConfirm}
        />}
    </div>
  );
}

export function WorkItemToolsSection() {
  const { accounts, loading, error, canManage } = useAccounts();
  const router = useRouter();

  return (
    <div>
      <SectionTitle>Work item tools</SectionTitle>
      <div className="mt-6">
        {TRACKER_ORDER.map((provider) => {
          const tool = TRACKERS[provider];
          const account = accounts.find((a) => a.provider === provider);
          return (
            <ConnectionRow key={provider} logo={tool.logo} logoClass={tool.logoClass} name={tool.name} account={account}>
              {canManage &&
                !loading &&
                (account ? (
                  <ManageMenu account={account} name={tool.name} />
                ) : (
                  <button type="button" onClick={() => router.push(`/config?tool=${provider}`)} className={btn}>
                    Connect
                  </button>
                ))}
            </ConnectionRow>
          );
        })}
      </div>
      {error && <p className={cn(errorText, 'mt-3')}>{error}</p>}
    </div>
  );
}

function ManageMenu({ account, name }: { account: IntegrationAccount; name: string }) {
  const dispatch = useDispatch<AppDispatch>();
  const [menu, setMenu] = useState<'closed' | 'menu' | 'confirm'>('closed');
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setMenu('closed'), []);
  const url = accountUrl(account);

  const test = async () => {
    setMenu('closed');
    const result = await dispatch(testIntegrationConnection(account.id));
    if (testIntegrationConnection.fulfilled.match(result)) {
      const { ok, message } = result.payload.result;
      if (ok) toast.success(message || `${name} connection works`);
      else toast.error(message || `${name} connection failed`);
    } else {
      toast.error(result.payload || `${name} connection failed`);
    }
  };

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={menu !== 'closed'}
        onClick={() => setMenu(menu === 'closed' ? 'menu' : 'closed')}
        className={btn}
      >
        Manage
      </button>
      {menu === 'menu' && (
        <FloatingPanel anchorRef={buttonRef} onClose={close} role="menu" aria-label={`Manage ${name}`} className={cn(menuPanel, 'w-52')}>
          {url && (
            <a role="menuitem" href={url} target="_blank" rel="noopener noreferrer" onClick={close} className={menuItem}>
              Open {name}
            </a>
          )}
          <button type="button" role="menuitem" onClick={test} className={menuItem}>
            Test connection
          </button>
          <button type="button" role="menuitem" onClick={() => setMenu('confirm')} className={cn(menuItem, 'text-red-600 dark:text-red-400')}>
            Disconnect
          </button>
        </FloatingPanel>
      )}
      {menu === 'confirm' && (
        <DisconnectConfirm
          anchorRef={buttonRef}
          account={account}
          name={name}
          onClose={close}
        />
      )}
    </>
  );
}
