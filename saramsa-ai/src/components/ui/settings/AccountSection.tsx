'use client';

import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { requestPasswordReset } from '@/lib/auth';
import { endpoints } from '@/lib/endpoints';
import { useAuth } from '@/lib/useAuth';
import { cn } from '@/components/ui/utils';
import { Row, SectionTitle, btn, errorText, input, subText } from './ui';

export function AccountSection() {
  const { user, refreshUser, logout } = useAuth();
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reset, setReset] = useState<'idle' | 'sending' | 'sent'>('idle');

  useEffect(() => {
    setFirstName(user?.firstName ?? '');
    setLastName(user?.lastName ?? '');
  }, [user?.firstName, user?.lastName]);

  const dirty = firstName.trim() !== (user?.firstName ?? '') || lastName.trim() !== (user?.lastName ?? '');

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await apiRequest('patch', endpoints.me(), { firstName: firstName.trim(), lastName: lastName.trim() });
      await refreshUser();
      toast.success('Name saved');
    } catch (err) {
      setError(getApiErrorMessage(err, 'Could not save your name.'));
    } finally {
      setSaving(false);
    }
  };

  const sendReset = async () => {
    if (!user?.email) return;
    setReset('sending');
    setError(null);
    try {
      await requestPasswordReset(user.email);
      setReset('sent');
    } catch (err) {
      setReset('idle');
      setError(err instanceof Error ? err.message : 'Could not send the reset link.');
    }
  };

  const signOut = async () => {
    try {
      await logout();
    } finally {
      window.location.href = '/login';
    }
  };

  return (
    <div>
      <SectionTitle>Account</SectionTitle>
      <div className="mt-6">
        <Row label="Name">
          <form
            className="flex min-w-0 flex-1 flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (dirty && !saving) save();
            }}
          >
            <input
              aria-label="First name"
              placeholder="First name"
              value={firstName}
              onChange={(e) => setFirstName(e.target.value)}
              className={cn(input, 'w-full sm:w-[9.5rem]')}
            />
            <input
              aria-label="Last name"
              placeholder="Last name"
              value={lastName}
              onChange={(e) => setLastName(e.target.value)}
              className={cn(input, 'w-full sm:w-[9.5rem]')}
            />
            <div className="flex-1" />
            <button type="submit" disabled={!dirty || saving} className={btn}>
              {saving ? 'Saving…' : 'Save'}
            </button>
          </form>
        </Row>
        <Row label="Email">
          <div className="min-w-0 truncate text-sm text-zinc-800 dark:text-zinc-200">{user?.email}</div>
        </Row>
        <Row label="Password">
          {reset === 'sent' && <div className={subText}>Reset link sent to your email</div>}
          <div className="flex-1" />
          {reset !== 'sent' && (
            <button type="button" onClick={sendReset} disabled={reset === 'sending'} className={btn}>
              {reset === 'sending' ? 'Sending…' : 'Change password'}
            </button>
          )}
        </Row>
        <Row>
          <div className="flex-1" />
          <button
            type="button"
            onClick={signOut}
            className="text-sm text-zinc-500 transition hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
          >
            Log out
          </button>
        </Row>
        {error && (
          <p role="alert" className={cn(errorText, 'mt-2')}>
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
