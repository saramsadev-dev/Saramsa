'use client';

import { useEffect, useRef, useState, type CSSProperties, type FormEvent, type KeyboardEvent, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { AnimatePresence, LayoutGroup, motion, useReducedMotion } from 'framer-motion';
import { cn } from '@/components/ui/utils';
import { getApiErrorMessage } from '@/lib/apiRequest';
import { forceUnlockBodyScroll } from '@/lib/bodyScrollLock';
import type { WorkProvider } from '@/lib/providers';
import { safeReturnTo } from '@/lib/safeReturnTo';
import {
  connectIntegration,
  listAsanaWorkspaces,
  listIntegrationAccounts,
  type ConnectIntegrationBody,
  type IntegrationAccount,
} from '@/store/features/integrations/integrationsSlice';
import styles from './IntegrationSetup.module.css';

/** Where Skip and Continue lead when no `?returnTo=` was given. */
const NEXT_ROUTE = '/';

type FieldName = 'domain' | 'email' | 'organization' | 'token';

interface Field {
  name: FieldName;
  label: string;
  placeholder?: string;
  type?: 'text' | 'email' | 'password';
  autoComplete?: string;
}

interface Tool {
  name: string;
  logo: string;
  /** Extra classes for the logo, e.g. to keep a white mark visible on a light background. */
  logoClass?: string;
  /** RGB triplet for the glow behind the preview. */
  glow: string;
  path: string;
  help: string;
  fields: Field[];
  preview: ReactNode;
  accountLabel: (account: IntegrationAccount) => string;
}

const ORDER: WorkProvider[] = ['jira', 'azure', 'asana', 'linear'];

const ITEM = {
  title: 'Coupon field disappears after the payment step',
  quote: 'Coupon field disappears after I go back from the payment step.',
};

const titleClass = 'text-[19px] font-medium leading-snug text-zinc-900 dark:text-zinc-50';
const quoteClass = 'border-l-2 border-zinc-300 pl-3 text-sm text-zinc-600 dark:border-zinc-700 dark:text-zinc-400';

/** "acme.atlassian.net (Jira)" -> "acme.atlassian.net" */
const withoutProviderSuffix = (account: IntegrationAccount) => account.displayName.replace(/\s*\([^()]*\)$/, '');

const TOOLS: Record<WorkProvider, Tool> = {
  jira: {
    name: 'Jira',
    logo: '/integrations/jira.svg',
    glow: '38, 132, 255',
    path: 'acme / WEB',
    help: 'https://id.atlassian.com/manage-profile/security/api-tokens',
    fields: [
      { name: 'domain', label: 'Site', placeholder: 'acme.atlassian.net', autoComplete: 'url' },
      { name: 'email', label: 'Email', placeholder: 'you@acme.com', type: 'email', autoComplete: 'email' },
      { name: 'token', label: 'API token', type: 'password', autoComplete: 'off' },
    ],
    accountLabel: (a) => a.config.domain || withoutProviderSuffix(a),
    preview: (
      <>
        <div className="flex items-center gap-2 text-xs">
          <span className="grid h-4 w-4 place-items-center rounded-[3px] bg-[#E2483D]">
            <span className="h-1.5 w-1.5 rounded-full bg-white" />
          </span>
          <span className="font-mono font-medium text-[#0C66E4] dark:text-[#579DFF]">WEB-142</span>
        </div>
        <h3 className={cn('mt-3', titleClass)}>{ITEM.title}</h3>
        <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-[3px] bg-zinc-100 px-1.5 py-0.5 font-semibold uppercase tracking-wide text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
            To do
          </span>
          <span className="flex items-center gap-1 text-[#C9372C] dark:text-[#F87168]">
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
              <path d="M2 7.5 6 3.5l4 4" stroke="currentColor" strokeWidth="1.6" fill="none" />
            </svg>
            High
          </span>
        </div>
        <blockquote className={cn('mt-5', quoteClass)}>{ITEM.quote}</blockquote>
      </>
    ),
  },
  azure: {
    name: 'Azure DevOps',
    logo: '/integrations/azure-devops.svg',
    glow: '0, 120, 212',
    path: 'acme / Checkout',
    help: 'https://learn.microsoft.com/azure/devops/organizations/accounts/use-personal-access-tokens-to-authenticate',
    fields: [
      { name: 'organization', label: 'Organization', placeholder: 'acme', autoComplete: 'organization' },
      { name: 'token', label: 'Personal access token', type: 'password', autoComplete: 'off' },
    ],
    accountLabel: (a) => (a.config.organization ? `dev.azure.com/${a.config.organization}` : withoutProviderSuffix(a)),
    preview: (
      <div className="flex gap-4">
        <span className="w-1 rounded-full bg-[#CC293D]" />
        <div className="flex-1">
          <div className="text-xs text-zinc-500">
            <span className="font-medium text-zinc-700 dark:text-zinc-300">Bug</span> <span className="font-mono">4821</span>
          </div>
          <h3 className={cn('mt-2', titleClass)}>{ITEM.title}</h3>
          <dl className="mt-4 grid grid-cols-3 gap-4 text-xs">
            <div>
              <dt className="text-zinc-500">State</dt>
              <dd className="mt-1 flex items-center gap-1.5 text-zinc-700 dark:text-zinc-300">
                <span className="h-2 w-2 rounded-full bg-zinc-400 dark:bg-zinc-500" />
                New
              </dd>
            </div>
            <div>
              <dt className="text-zinc-500">Priority</dt>
              <dd className="mt-1 text-zinc-700 dark:text-zinc-300">2</dd>
            </div>
            <div>
              <dt className="text-zinc-500">Area</dt>
              <dd className="mt-1 text-zinc-700 dark:text-zinc-300">Checkout</dd>
            </div>
          </dl>
          <blockquote className={cn('mt-5', quoteClass)}>{ITEM.quote}</blockquote>
        </div>
      </div>
    ),
  },
  asana: {
    name: 'Asana',
    logo: '/integrations/asana.svg',
    glow: '240, 106, 106',
    path: 'Acme / Checkout',
    help: 'https://app.asana.com/0/my-apps',
    fields: [{ name: 'token', label: 'Personal access token', type: 'password', autoComplete: 'off' }],
    accountLabel: (a) => a.config.workspaceName || withoutProviderSuffix(a),
    preview: (
      <>
        <div className="flex items-start gap-3">
          <span className="mt-1 grid h-5 w-5 shrink-0 place-items-center rounded-full ring-1 ring-zinc-300 dark:ring-zinc-600">
            <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
              <path d="M2 5.2 4.2 7.4 8 3" stroke="#71717a" strokeWidth="1.4" fill="none" />
            </svg>
          </span>
          <h3 className={titleClass}>{ITEM.title}</h3>
        </div>
        <div className="mt-4 flex gap-2 pl-8 text-xs">
          <span className="rounded-full bg-[#F06A6A]/15 px-2.5 py-0.5 text-[#C24545] dark:text-[#F59A9A]">High</span>
          <span className="rounded-full bg-zinc-100 px-2.5 py-0.5 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400">
            Checkout
          </span>
        </div>
        <blockquote className={cn('ml-8 mt-5', quoteClass)}>{ITEM.quote}</blockquote>
      </>
    ),
  },
  linear: {
    name: 'Linear',
    logo: '/integrations/linear.svg',
    logoClass: 'invert dark:invert-0',
    glow: '94, 106, 210',
    path: 'Acme / Engineering',
    help: 'https://linear.app/settings/account/security',
    fields: [{ name: 'token', label: 'API key', type: 'password', autoComplete: 'off' }],
    accountLabel: withoutProviderSuffix,
    preview: (
      <>
        <div className="flex items-center gap-2 text-xs text-zinc-500">
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
            <circle cx="7" cy="7" r="5.5" stroke="#a1a1aa" strokeWidth="1.5" strokeDasharray="2.2 1.6" fill="none" />
          </svg>
          <span className="font-mono">ENG-87</span>
          <span className="ml-auto flex items-end gap-[2px]">
            <span className="h-1.5 w-[3px] rounded-sm bg-zinc-600 dark:bg-zinc-300" />
            <span className="h-2.5 w-[3px] rounded-sm bg-zinc-600 dark:bg-zinc-300" />
            <span className="h-3.5 w-[3px] rounded-sm bg-zinc-300 dark:bg-zinc-600" />
          </span>
        </div>
        <h3 className={cn('mt-3', titleClass)}>{ITEM.title}</h3>
        <div className="mt-4 flex gap-2 text-xs">
          <span className="flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-zinc-700 ring-1 ring-zinc-300 dark:text-zinc-300 dark:ring-zinc-700">
            <span className="h-1.5 w-1.5 rounded-full bg-[#EB5757]" />
            Bug
          </span>
        </div>
        <blockquote className={cn('mt-5', quoteClass)}>{ITEM.quote}</blockquote>
      </>
    ),
  },
};

type Values = Record<FieldName, string>;
const EMPTY_VALUES: Values = { domain: '', email: '', organization: '', token: '' };

interface AsanaWorkspace {
  id: string;
  name: string;
}

function connectBody(provider: WorkProvider, v: Values, workspaceGid: string): ConnectIntegrationBody {
  const token = v.token.trim();
  switch (provider) {
    case 'jira':
      return { provider, domain: v.domain.trim(), email: v.email.trim(), token };
    case 'azure':
      return { provider, organization: v.organization.trim(), token };
    case 'asana':
      return { provider, token, workspaceGid };
    case 'linear':
      return { provider, token };
  }
}

const EASE_OUT = [0.22, 1, 0.36, 1] as const;
const EASE_IN = [0.4, 0, 1, 1] as const;
const INSTANT = { duration: 0 };

const inputClass =
  'h-10 short:h-9 shorter:h-8 w-full min-w-0 rounded-lg border border-zinc-200 bg-white px-3 text-sm text-zinc-800 placeholder-zinc-500 outline-none transition ' +
  'focus:border-zinc-300 focus:shadow-[0_0_0_3px_rgba(255,137,33,.15)] ' +
  'dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-200 dark:placeholder-zinc-500 dark:focus:border-zinc-700';

export function IntegrationSetup() {
  const router = useRouter();
  const reduceMotion = useReducedMotion();
  const [current, setCurrent] = useState<WorkProvider>('jira');
  const [accounts, setAccounts] = useState<Partial<Record<WorkProvider, IntegrationAccount>>>({});
  const [loaded, setLoaded] = useState(false);
  const [open, setOpen] = useState(false);
  // True from opening until the form's exit animation has finished.
  const [formPresent, setFormPresent] = useState(false);
  const [values, setValues] = useState<Values>(EMPTY_VALUES);
  const [workspaces, setWorkspaces] = useState<AsanaWorkspace[] | null>(null);
  const [workspaceGid, setWorkspaceGid] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // ?returnTo=<same-origin path> (e.g. from Configure & Push): where to go once a tool is connected.
  const [returnTo, setReturnTo] = useState<string | null>(null);
  const radioRefs = useRef<Partial<Record<WorkProvider, HTMLButtonElement | null>>>({});
  const firstInputRef = useRef<HTMLInputElement | null>(null);
  // The tool on screen right now, so a reply to an earlier tool's request can't
  // write into the form of the tool the user has since switched to.
  const currentRef = useRef(current);
  currentRef.current = current;

  const tool = TOOLS[current];
  const account = accounts[current];

  useEffect(() => {
    forceUnlockBodyScroll();
    // ?tool=<provider> (from Settings > Work item tools) picks the tool to show.
    const query = new URLSearchParams(window.location.search);
    const requested = query.get('tool');
    setReturnTo(safeReturnTo(query.get('returnTo')));
    const preselected = (ORDER as string[]).includes(requested ?? '') ? (requested as WorkProvider) : null;
    if (preselected) setCurrent(preselected);
    let cancelled = false;
    listIntegrationAccounts()
      .then((list) => {
        if (cancelled) return;
        const byProvider: Partial<Record<WorkProvider, IntegrationAccount>> = {};
        for (const acc of list) {
          if ((ORDER as string[]).includes(acc.provider)) byProvider[acc.provider as WorkProvider] = acc;
        }
        setAccounts(byProvider);
        const firstConnected = ORDER.find((p) => byProvider[p]);
        if (firstConnected && !preselected) setCurrent(firstConnected);
      })
      .catch(() => {
        // Nothing is shown as connected; connecting still reports its own errors.
      })
      .finally(() => {
        if (!cancelled) setLoaded(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (open) firstInputRef.current?.focus({ preventScroll: true });
  }, [open]);

  const resetForm = () => {
    setValues(EMPTY_VALUES);
    setWorkspaces(null);
    setWorkspaceGid('');
    setError(null);
  };

  const select = (provider: WorkProvider) => {
    if (provider === current) return;
    setCurrent(provider);
    setOpen(false);
    resetForm();
  };

  const onRadioKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const index = ORDER.indexOf(current);
    let next: number | null = null;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') next = (index + 1) % ORDER.length;
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') next = (index - 1 + ORDER.length) % ORDER.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = ORDER.length - 1;
    if (next === null) return;
    event.preventDefault();
    const provider = ORDER[next];
    select(provider);
    radioRefs.current[provider]?.focus();
  };

  const setValue = (name: FieldName, value: string) => {
    setValues((prev) => ({ ...prev, [name]: value }));
    if (name === 'token' && workspaces) {
      setWorkspaces(null);
      setWorkspaceGid('');
    }
  };

  const filled = tool.fields.every((f) => values[f.name].trim() !== '') && (!workspaces || workspaceGid !== '');

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!filled || busy) return;
    const provider = current;
    setBusy(true);
    setError(null);
    try {
      let gid = workspaceGid;
      if (provider === 'asana' && !workspaces) {
        const found = await listAsanaWorkspaces(values.token.trim());
        if (currentRef.current !== provider) return;
        if (found.length !== 1) {
          setWorkspaces(found);
          if (found.length === 0) setError('No Asana workspaces found for this token.');
          return;
        }
        gid = found[0].id;
      }
      const connected = await connectIntegration(connectBody(provider, values, gid));
      setAccounts((prev) => ({ ...prev, [provider]: connected }));
      if (currentRef.current !== provider) return;
      setOpen(false);
      resetForm();
      if (returnTo) router.push(returnTo);
    } catch (err) {
      if (currentRef.current === provider) setError(getApiErrorMessage(err, 'Could not connect.'));
    } finally {
      setBusy(false);
    }
  };

  const enterTransition = reduceMotion ? INSTANT : { duration: 0.45, ease: EASE_OUT, delay: 0.1 };
  const exitTransition = reduceMotion ? INSTANT : { duration: 0.28, ease: EASE_IN };
  const glideTransition = reduceMotion ? INSTANT : { duration: 0.5, ease: EASE_OUT };
  const buttonTransition = reduceMotion ? INSTANT : { duration: 0.25, ease: EASE_OUT, delay: 0.3 };

  return (
    <div className="relative mx-auto flex min-h-full w-full max-w-[1120px] flex-col px-4 text-zinc-700 antialiased sm:px-6 dark:text-zinc-300">
      <header className="absolute right-4 top-4 z-10 sm:right-6">
        <button
          type="button"
          onClick={() => router.push(returnTo ?? NEXT_ROUTE)}
          className="text-sm text-zinc-500 transition hover:text-zinc-800 dark:hover:text-zinc-300"
        >
          Skip
        </button>
      </header>

      <div className="flex flex-1 flex-col items-center justify-center gap-6 py-10 short:gap-4 short:py-6 shorter:gap-3 shorter:py-3">
        <h1 className="text-center text-[26px] font-medium tracking-tight text-zinc-900 sm:text-[30px] short:sm:text-[26px] shorter:sm:text-[22px] dark:text-zinc-50">
          Send work items to{' '}
          <span key={current} className={cn('inline-block', styles.fade)}>
            {tool.name}
          </span>
        </h1>

        <div
          role="radiogroup"
          aria-label="Destination"
          onKeyDown={onRadioKeyDown}
          className="grid w-full grid-cols-2 gap-1 rounded-xl bg-zinc-100 p-1 ring-1 ring-zinc-200 sm:flex sm:w-auto dark:bg-zinc-900 dark:ring-zinc-800/80"
        >
          {ORDER.map((provider) => {
            const checked = provider === current;
            return (
              <button
                key={provider}
                ref={(el) => {
                  radioRefs.current[provider] = el;
                }}
                type="button"
                role="radio"
                aria-checked={checked}
                tabIndex={checked ? 0 : -1}
                onClick={() => select(provider)}
                className={cn(
                  'flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-3.5 py-2 text-sm transition sm:justify-start',
                  checked
                    ? 'bg-white text-zinc-900 shadow-[inset_0_0_0_1px_#e4e4e7,0_1px_2px_rgba(0,0,0,.06)] dark:bg-zinc-800 dark:text-zinc-50 dark:shadow-[inset_0_0_0_1px_#2e2e33,0_1px_2px_rgba(0,0,0,.4)]'
                    : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200',
                )}
              >
                {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
                <img src={TOOLS[provider].logo} alt="" className={cn('h-[18px] w-[18px]', TOOLS[provider].logoClass)} />
                {TOOLS[provider].name}
              </button>
            );
          })}
        </div>

        {/* On desktop the stage reserves the open form's height, so opening it never moves the heading. */}
        <LayoutGroup>
          <div className="flex w-full flex-col items-center gap-6 lg:min-h-[428px] short:lg:min-h-[364px] shorter:lg:min-h-[336px] lg:flex-row lg:justify-center lg:gap-8">
            <motion.div
              layout="position"
              transition={{ layout: glideTransition }}
              className="relative w-full lg:w-[min(600px,calc(100%-472px))] lg:shrink-0"
            >
              <section
                aria-live="polite"
                className={cn(styles.stage, 'w-full')}
                style={{ '--glow': tool.glow } as CSSProperties}
              >
                <div className="overflow-hidden rounded-2xl bg-white shadow-[0_30px_80px_-20px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-card dark:shadow-[0_30px_80px_-20px_rgba(0,0,0,.8)] dark:ring-zinc-800">
                  <div className="flex items-center gap-2 border-b border-zinc-200 px-4 py-2.5 dark:border-zinc-800/80">
                    {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
                    <img src={tool.logo} alt="" className={cn('h-4 w-4', tool.logoClass)} />
                    <span className="truncate text-xs text-zinc-500">{tool.path}</span>
                    {account && (
                      <span className="ml-auto flex min-w-0 items-center gap-2 text-xs text-zinc-600 dark:text-zinc-400">
                        <span className={cn(styles.dot, 'shrink-0')} />
                        <span data-account className="truncate">
                          {tool.accountLabel(account)}
                        </span>
                      </span>
                    )}
                  </div>
                  <div key={current} className={cn(styles.fade, 'p-5 sm:p-6 short:sm:p-5 shorter:sm:p-4')}>
                    {tool.preview}
                  </div>
                </div>
              </section>

              {/* Leaves in the same frame the form mounts and returns once the form has gone,
                  so each open or close is a single glide of the card. */}
              {!formPresent && (
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1, transition: buttonTransition }}
                  className="mt-7 flex h-10 justify-center short:mt-5 shorter:mt-4"
                >
                  {loaded &&
                    (account ? (
                      <button
                        type="button"
                        onClick={() => router.push(returnTo ?? NEXT_ROUTE)}
                        className="rounded-lg bg-orange-500 px-6 py-2.5 text-sm font-medium text-zinc-950 transition hover:bg-orange-400 active:scale-[.98]"
                      >
                        Continue
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          setOpen(true);
                          setFormPresent(true);
                        }}
                        className="rounded-lg bg-orange-500 px-6 py-2.5 text-sm font-medium text-zinc-950 transition hover:bg-orange-400 active:scale-[.98]"
                      >
                        Connect {tool.name}
                      </button>
                    ))}
                </motion.div>
              )}
            </motion.div>

            <AnimatePresence onExitComplete={() => setFormPresent(false)}>
              {open && (
                <motion.form
                  key="connect-form"
                  noValidate
                  onSubmit={submit}
                  initial={{ opacity: 0, x: 48 }}
                  animate={{ opacity: 1, x: 0, transition: enterTransition }}
                  exit={{ opacity: 0, x: 48, transition: exitTransition }}
                  className="flex w-full flex-col rounded-2xl bg-white p-5 shadow-[0_30px_80px_-20px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 lg:w-[440px] lg:shrink-0 short:p-4 dark:bg-card dark:shadow-[0_30px_80px_-20px_rgba(0,0,0,.8)] dark:ring-zinc-800"
                >
                  <div className="mb-4 flex items-center gap-3 short:mb-3">
                    {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
                    <img src={tool.logo} alt="" className={cn('h-6 w-6', tool.logoClass)} />
                    <h2 className="text-lg font-medium text-zinc-900 dark:text-zinc-50">{tool.name}</h2>
                  </div>
                  <div className="grid gap-3 short:gap-2">
                    {tool.fields.map((field, i) => (
                      <div key={field.name} className="grid min-w-0 gap-1.5">
                        <div className="flex items-baseline justify-between gap-3 text-xs text-zinc-500">
                          <label htmlFor={`connect-${current}-${field.name}`}>{field.label}</label>
                          {field.type === 'password' && (
                            <a
                              href={tool.help}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-xs text-zinc-500 underline-offset-4 transition hover:text-zinc-800 hover:underline dark:hover:text-zinc-300"
                            >
                              Get token
                            </a>
                          )}
                        </div>
                        <input
                          id={`connect-${current}-${field.name}`}
                          ref={i === 0 ? firstInputRef : undefined}
                          name={field.name}
                          type={field.type ?? 'text'}
                          placeholder={field.placeholder}
                          autoComplete={field.autoComplete}
                          spellCheck={false}
                          value={values[field.name]}
                          onChange={(e) => setValue(field.name, e.target.value)}
                          className={inputClass}
                        />
                      </div>
                    ))}
                    {workspaces && workspaces.length > 0 && (
                      <label className={cn('grid min-w-0 gap-1.5', styles.fade)}>
                        <span className="text-xs text-zinc-500">Workspace</span>
                        <select
                          name="workspace"
                          value={workspaceGid}
                          onChange={(e) => setWorkspaceGid(e.target.value)}
                          className={cn(inputClass, 'appearance-auto')}
                        >
                          <option value="" disabled>
                            Choose…
                          </option>
                          {workspaces.map((ws) => (
                            <option key={ws.id} value={ws.id}>
                              {ws.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                  </div>

                  {error && (
                    <p role="alert" className="mt-3 text-sm text-red-600 dark:text-red-400">
                      {error}
                    </p>
                  )}

                  <p className="mt-3 text-xs text-zinc-500 short:mt-2">Stored encrypted. Only used to create items.</p>

                  <div className="mt-auto flex flex-col gap-1.5 pt-5 short:pt-3">
                    <button
                      type="submit"
                      disabled={!filled || busy}
                      className={cn(
                        'h-10 w-full rounded-lg bg-orange-500 text-sm font-medium text-zinc-950 transition hover:bg-orange-400',
                        busy ? 'disabled:cursor-wait' : 'disabled:cursor-not-allowed disabled:bg-zinc-200 disabled:text-zinc-500 dark:disabled:bg-zinc-800',
                      )}
                    >
                      {busy ? 'Checking…' : 'Connect'}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        resetForm();
                      }}
                      className="h-9 w-full rounded-lg text-sm text-zinc-500 transition hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
                    >
                      Cancel
                    </button>
                  </div>
                </motion.form>
              )}
            </AnimatePresence>
          </div>
        </LayoutGroup>
      </div>
    </div>
  );
}
