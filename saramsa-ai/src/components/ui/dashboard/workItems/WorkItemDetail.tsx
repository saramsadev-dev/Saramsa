'use client';

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type Ref } from 'react';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { getApiErrorMessage } from '@/lib/apiRequest';
import * as workItemsApi from '@/lib/workItemsApi';
import type { WorkItem, WorkItemPriority, WorkItemType, WorkItemUpdate } from '@/types/api';
import { evidenceLabel, joinCriteria, splitCriteria } from './workItemBuckets';

export const PRIORITY_TEXT: Record<WorkItemPriority, string> = {
  critical: 'text-red-600 dark:text-red-400',
  high: 'text-orange-600 dark:text-orange-400',
  medium: 'text-amber-600 dark:text-amber-400',
  low: 'text-zinc-500 dark:text-zinc-400',
};
const PRIORITIES: WorkItemPriority[] = ['critical', 'high', 'medium', 'low'];
const TYPES: WorkItemType[] = ['bug', 'story', 'feature', 'task'];
const REWRITE_CHIPS = ['Make it shorter', 'Sharper acceptance criteria', 'Write it as a user story', 'Add the customer impact'];

export const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

const editable =
  'w-full resize-none rounded-md bg-transparent outline-none transition read-only:cursor-default hover:bg-zinc-100 focus:bg-zinc-100 focus:ring-1 focus:ring-zinc-300 read-only:hover:bg-transparent dark:hover:bg-zinc-900 dark:focus:bg-zinc-900 dark:focus:ring-zinc-700 dark:read-only:hover:bg-transparent';
export const chip =
  'rounded-md px-2.5 py-1 text-xs text-zinc-700 ring-1 ring-zinc-300 transition hover:bg-zinc-100 disabled:opacity-50 dark:text-zinc-300 dark:ring-zinc-700 dark:hover:bg-zinc-900';
export const actionBtn =
  'inline-flex h-9 items-center gap-2 rounded-lg px-3.5 text-sm text-zinc-800 ring-1 ring-zinc-300 transition hover:bg-zinc-100 disabled:opacity-50 dark:text-zinc-200 dark:ring-zinc-700 dark:hover:bg-zinc-900';
/** A keyboard-shortcut hint; hidden on touch screens, where there is no keyboard to press it on. */
export const kbd =
  'rounded border border-zinc-300 px-1.5 font-mono text-[11px] leading-[18px] text-zinc-500 pointer-coarse:hidden dark:border-zinc-700 dark:text-zinc-400';

function AutoText({
  value,
  onChange,
  onBlur,
  onKeyDown,
  className,
  placeholder,
  readOnly,
  inputRef,
  label,
}: {
  value: string;
  onChange: (v: string) => void;
  onBlur?: (e: React.FocusEvent<HTMLTextAreaElement>) => void;
  onKeyDown?: (e: KeyboardEvent<HTMLTextAreaElement>) => void;
  className?: string;
  placeholder?: string;
  readOnly?: boolean;
  inputRef?: Ref<HTMLTextAreaElement>;
  label: string;
}) {
  const own = useRef<HTMLTextAreaElement | null>(null);
  useLayoutEffect(() => {
    const el = own.current;
    if (!el) return;
    el.style.height = '0px';
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);
  return (
    <textarea
      ref={(el) => {
        own.current = el;
        if (typeof inputRef === 'function') inputRef(el);
        else if (inputRef) (inputRef as React.MutableRefObject<HTMLTextAreaElement | null>).current = el;
      }}
      rows={1}
      aria-label={label}
      value={value}
      readOnly={readOnly}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
      onBlur={onBlur}
      onKeyDown={onKeyDown}
      className={`${editable} ${className ?? ''}`}
    />
  );
}

function Pick<T extends string>({
  value,
  options,
  onChange,
  disabled,
  className,
  optionClass,
  label,
}: {
  value: T;
  options: T[];
  onChange: (v: T) => void;
  disabled?: boolean;
  className?: string;
  /** Text colour for each option in the menu (e.g. priority colours). */
  optionClass?: (v: T) => string;
  label: string;
}) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    if (!open) return;
    // The floating panel stays hidden until it has measured its position, and a
    // hidden element can't take focus, so focus the current option a frame later.
    const frame = requestAnimationFrame(() => itemRefs.current[Math.max(0, options.indexOf(value))]?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open, options, value]);

  const choose = (o: T) => {
    setOpen(false);
    buttonRef.current?.focus();
    if (o !== value) onChange(o);
  };

  const onMenuKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = itemRefs.current.findIndex((el) => el === document.activeElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      e.stopPropagation();
      const next = (i + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
      itemRefs.current[next]?.focus();
    } else if (e.key === 'Escape') {
      e.stopPropagation();
      setOpen(false);
      buttonRef.current?.focus();
    }
  };

  if (disabled) {
    return <span className={`rounded-md px-2 py-0.5 text-xs ring-1 ring-zinc-200 dark:ring-zinc-800 ${className ?? ''}`}>{cap(value)}</span>;
  }

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-label={`${label}: ${cap(value)}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex items-center gap-1.5 rounded-md py-0.5 pl-2 pr-1.5 text-xs ring-1 ring-zinc-200 transition hover:bg-zinc-100 dark:ring-zinc-800 dark:hover:bg-zinc-900 ${open ? 'bg-zinc-100 dark:bg-zinc-900' : ''} ${className ?? ''}`}
      >
        {cap(value)}
        <svg width="8" height="8" viewBox="0 0 10 10" aria-hidden="true" className="opacity-60">
          <path d="m2 3.5 3 3 3-3" stroke="currentColor" strokeWidth="1.6" fill="none" />
        </svg>
      </button>
      {open && (
        <FloatingPanel
          anchorRef={buttonRef}
          onClose={close}
          align="start"
          role="listbox"
          aria-label={label}
          className="z-50 w-36 rounded-lg bg-white py-1 text-sm shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-card dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800"
        >
          <div data-pick-menu onKeyDown={onMenuKey}>
            {options.map((o, i) => (
              <button
                key={o}
                ref={(el) => {
                  itemRefs.current[i] = el;
                }}
                type="button"
                role="option"
                aria-selected={o === value}
                onClick={() => choose(o)}
                className={`flex w-full items-center px-3 py-1.5 text-left outline-none transition hover:bg-zinc-100 focus-visible:bg-zinc-100 dark:hover:bg-zinc-800/80 dark:focus-visible:bg-zinc-800/80 ${optionClass ? optionClass(o) : 'text-zinc-700 dark:text-zinc-300'}`}
              >
                {cap(o)}
                {o === value && (
                  <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" className="ml-auto text-zinc-500">
                    <path d="m2.5 6.5 2.5 2.5 4.5-5" stroke="currentColor" strokeWidth="1.6" fill="none" />
                  </svg>
                )}
              </button>
            ))}
          </div>
        </FloatingPanel>
      )}
    </>
  );
}

type Rewrite =
  | { stage: 'ask' }
  | { stage: 'loading'; instruction: string }
  | { stage: 'error'; instruction: string; error: string }
  | { stage: 'result'; instruction: string; proposal: workItemsApi.WorkItemRewrite };

export interface WorkItemDetailProps {
  projectId: string;
  item: WorkItem;
  feature: string;
  canEdit: boolean;
  edited: boolean;
  rewriteOpen: boolean;
  onRewriteOpenChange: (open: boolean) => void;
  /** PATCH the item; resolves false (and has reported the error) when it failed. */
  onSave: (fields: WorkItemUpdate) => Promise<boolean>;
}

export function WorkItemDetail({ projectId, item, feature, canEdit, edited, rewriteOpen, onRewriteOpenChange, onSave }: WorkItemDetailProps) {
  const [title, setTitle] = useState(item.title);
  const [description, setDescription] = useState(item.description);
  const [criteria, setCriteria] = useState<string[]>(() => splitCriteria(item.acceptanceCriteria));
  const titleRef = useRef<HTMLTextAreaElement | null>(null);
  const descRef = useRef<HTMLTextAreaElement | null>(null);
  const criteriaBox = useRef<HTMLUListElement | null>(null);
  const criteriaRefs = useRef<(HTMLTextAreaElement | null)[]>([]);
  const focusLine = useRef<number | null>(null);
  const [rewrite, setRewrite] = useState<Rewrite | null>(null);
  const [instruction, setInstruction] = useState('');

  // Take the server's copy unless that field is being typed in.
  useEffect(() => {
    if (document.activeElement !== titleRef.current) setTitle(item.title);
  }, [item.title]);
  useEffect(() => {
    if (document.activeElement !== descRef.current) setDescription(item.description);
  }, [item.description]);
  useEffect(() => {
    if (!criteriaBox.current?.contains(document.activeElement)) setCriteria(splitCriteria(item.acceptanceCriteria));
  }, [item.acceptanceCriteria]);

  useEffect(() => {
    if (focusLine.current === null) return;
    criteriaRefs.current[focusLine.current]?.focus();
    focusLine.current = null;
  });

  useEffect(() => {
    setRewrite(rewriteOpen ? { stage: 'ask' } : null);
    setInstruction('');
  }, [rewriteOpen]);

  const readOnly = !canEdit || item.pushStatus === 'pushed' || item.status === 'dismissed';
  const shownCriteria = criteria.length > 0 ? criteria : [''];

  /**
   * Escape cancels an edit: put the field back to the saved value and leave it without saving.
   * The blur that follows sees this flag and skips the save. Stopping propagation keeps the
   * review's window-level Escape handler (close dialogs, blur) out of it.
   */
  const cancelling = useRef(false);
  const cancelOnEscape = (revert: () => void) => (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key !== 'Escape') return false;
    e.preventDefault();
    e.stopPropagation();
    cancelling.current = true;
    revert();
    e.currentTarget.blur();
    cancelling.current = false;
    return true;
  };

  const saveTitle = () => {
    if (cancelling.current) return;
    const next = title.trim();
    if (!next) return setTitle(item.title);
    if (next !== item.title) void onSave({ title: next });
  };
  const saveDescription = () => {
    if (cancelling.current) return;
    if (description !== item.description) void onSave({ description });
  };
  const saveCriteria = (e: React.FocusEvent) => {
    if (cancelling.current) return;
    if (criteriaBox.current?.contains(e.relatedTarget as Node | null)) return;
    const next = joinCriteria(criteria);
    if (next !== joinCriteria(splitCriteria(item.acceptanceCriteria))) void onSave({ acceptanceCriteria: next });
  };

  const criteriaKey = (i: number) => (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (cancelOnEscape(() => setCriteria(splitCriteria(item.acceptanceCriteria)))(e)) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      setCriteria((c) => {
        const lines = c.length > 0 ? [...c] : [''];
        lines.splice(i + 1, 0, '');
        return lines;
      });
      focusLine.current = i + 1;
    } else if (e.key === 'Backspace' && shownCriteria[i] === '' && shownCriteria.length > 1) {
      e.preventDefault();
      setCriteria((c) => c.filter((_, j) => j !== i));
      focusLine.current = Math.max(0, i - 1);
    }
  };

  const runRewrite = async (text: string) => {
    const ask = text.trim();
    if (!ask) return;
    setRewrite({ stage: 'loading', instruction: ask });
    try {
      const proposal = await workItemsApi.rewriteWorkItem(projectId, item.id, ask);
      setRewrite((r) => (r && r.stage === 'loading' ? { stage: 'result', instruction: ask, proposal } : r));
    } catch (err) {
      setRewrite((r) =>
        r && r.stage === 'loading' ? { stage: 'error', instruction: ask, error: getApiErrorMessage(err, 'The rewrite failed.') } : r,
      );
    }
  };

  const applyRewrite = async (proposal: workItemsApi.WorkItemRewrite) => {
    const ok = await onSave(proposal);
    if (ok) onRewriteOpenChange(false);
  };

  const quotes = item.evidence ?? [];
  const said = evidenceLabel(quotes);

  return (
    <div key={item.id} className="animate-[wi-in_.18s_ease]">
      <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-500">
        <Pick
          label="Priority"
          value={item.priority}
          options={PRIORITIES}
          disabled={readOnly}
          onChange={(priority) => void onSave({ priority })}
          className={PRIORITY_TEXT[item.priority]}
          optionClass={(p) => PRIORITY_TEXT[p]}
        />
        <Pick
          label="Type"
          value={item.type}
          options={TYPES}
          disabled={readOnly}
          onChange={(type) => void onSave({ type })}
          className="text-zinc-700 dark:text-zinc-300"
        />
        {feature && <span className="ml-1">{feature}</span>}
        {!edited && !readOnly && (
          <span className="ml-auto rounded bg-orange-500/10 px-1.5 py-0.5 text-orange-700 dark:text-orange-300">AI draft</span>
        )}
      </div>

      <AutoText
        label="Title"
        inputRef={titleRef}
        value={title}
        readOnly={readOnly}
        onChange={setTitle}
        onBlur={saveTitle}
        onKeyDown={(e) => {
          if (cancelOnEscape(() => setTitle(item.title))(e)) return;
          if (e.key === 'Enter') {
            e.preventDefault();
            e.currentTarget.blur();
          }
        }}
        className="-mx-2 mt-3 px-2 py-1 text-[22px] font-medium leading-snug tracking-tight text-zinc-950 dark:text-zinc-50"
      />
      <AutoText
        label="Description"
        inputRef={descRef}
        value={description}
        readOnly={readOnly}
        placeholder={readOnly ? '' : 'Add a description'}
        onChange={setDescription}
        onBlur={saveDescription}
        onKeyDown={(e) => {
          cancelOnEscape(() => setDescription(item.description))(e);
        }}
        className="-mx-2 mt-1 px-2 py-1 text-[15px] leading-relaxed text-zinc-700 placeholder:text-zinc-500 dark:text-zinc-300 dark:placeholder:text-zinc-500"
      />

      {rewrite && (
        <div className="mt-5 rounded-lg bg-zinc-50 p-4 ring-1 ring-zinc-200 dark:bg-zinc-900 dark:ring-zinc-800">
          {rewrite.stage === 'result' ? (
            <>
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="text-zinc-700 dark:text-zinc-300">AI rewrite: {rewrite.instruction}</span>
                <div className="flex-1" />
                <button
                  type="button"
                  onClick={() => void applyRewrite(rewrite.proposal)}
                  className="h-8 rounded-lg bg-zinc-900 px-3 text-sm text-white transition hover:bg-zinc-800 dark:bg-zinc-50 dark:text-zinc-950 dark:hover:bg-white"
                >
                  Use this
                </button>
                <button type="button" onClick={() => onRewriteOpenChange(false)} className={`${actionBtn} h-8`}>
                  Discard
                </button>
              </div>
              <Diff before={item.title} after={rewrite.proposal.title} className="mt-3 text-[15px]" />
              <Diff before={item.description} after={rewrite.proposal.description} className="mt-2 text-sm" />
              <CriteriaDiff before={splitCriteria(item.acceptanceCriteria)} after={splitCriteria(rewrite.proposal.acceptanceCriteria)} />
            </>
          ) : (
            <>
              <div className="text-sm text-zinc-700 dark:text-zinc-300">Rewrite with AI</div>
              <div className="mt-3 flex flex-wrap gap-2">
                {REWRITE_CHIPS.map((c) => (
                  <button key={c} type="button" disabled={rewrite.stage === 'loading'} onClick={() => void runRewrite(c)} className={chip}>
                    {c}
                  </button>
                ))}
              </div>
              <form
                className="mt-3 flex flex-wrap gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  void runRewrite(instruction);
                }}
              >
                <input
                  autoFocus
                  value={instruction}
                  maxLength={500}
                  onChange={(e) => setInstruction(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') onRewriteOpenChange(false);
                  }}
                  placeholder="Or say what to change"
                  className="h-9 min-w-0 flex-1 rounded-lg border border-zinc-300 bg-white px-3 text-sm text-zinc-900 outline-none placeholder:text-zinc-500 focus:border-zinc-500 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder:text-zinc-500 dark:focus:border-zinc-600"
                />
                <button type="submit" disabled={rewrite.stage === 'loading' || !instruction.trim()} className={actionBtn}>
                  {rewrite.stage === 'loading' ? 'Rewriting…' : 'Rewrite'}
                </button>
                <button type="button" onClick={() => onRewriteOpenChange(false)} className="h-9 px-2 text-sm text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">
                  Cancel
                </button>
              </form>
              {rewrite.stage === 'loading' && <div className="mt-3 text-sm text-zinc-500">Rewriting: {rewrite.instruction}…</div>}
              {rewrite.stage === 'error' && <div className="mt-3 text-sm text-red-600 dark:text-red-400">{rewrite.error}</div>}
            </>
          )}
        </div>
      )}

      <div className="mt-6 text-sm text-zinc-500">Acceptance criteria</div>
      <ul ref={criteriaBox} className="mt-1.5 space-y-0.5 text-[15px] text-zinc-800 dark:text-zinc-200">
        {readOnly && criteria.length === 0 ? (
          <li className="text-sm text-zinc-500">None</li>
        ) : (
          shownCriteria.map((line, i) => (
            <li key={i} className="flex gap-2">
              <span className="pt-0.5 text-zinc-500">–</span>
              <AutoText
                label={`Acceptance criterion ${i + 1}`}
                inputRef={(el) => {
                  criteriaRefs.current[i] = el;
                }}
                value={line}
                readOnly={readOnly}
                placeholder="Add a criterion"
                onChange={(v) =>
                  setCriteria((c) => {
                    const lines = c.length > 0 ? [...c] : [''];
                    lines[i] = v.replace(/\n/g, ' ');
                    return lines;
                  })
                }
                onBlur={saveCriteria}
                onKeyDown={criteriaKey(i)}
                className="flex-1 px-1 placeholder:text-zinc-500 dark:placeholder:text-zinc-500"
              />
            </li>
          ))
        )}
      </ul>

      <div className="mt-7 text-sm text-zinc-500">
        <span className="font-mono text-zinc-800 dark:text-zinc-300">{said.count}</span> {said.label}
      </div>
      <div className="mt-2 space-y-2 pb-4">
        {quotes.map((q, i) => (
          <p key={`${q.feedbackItemId}-${i}`} className="border-l-2 border-red-500/70 pl-3 text-sm text-zinc-700 dark:text-zinc-300">
            “{q.quote}”
          </p>
        ))}
      </div>
    </div>
  );
}

function Diff({ before, after, className }: { before: string; after: string; className?: string }) {
  if (before.trim() === after.trim()) return <div className={`${className} text-zinc-700 dark:text-zinc-300`}>{after}</div>;
  return (
    <div className={`${className} leading-relaxed`}>
      {before && <div className="text-zinc-500 line-through">{before}</div>}
      <div className="w-fit rounded-sm bg-green-500/15 px-1 text-zinc-900 dark:text-zinc-100">{after}</div>
    </div>
  );
}

function CriteriaDiff({ before, after }: { before: string[]; after: string[] }) {
  if (joinCriteria(before) === joinCriteria(after)) return null;
  return (
    <ul className="mt-3 space-y-1 text-sm">
      {before.map((l, i) => (
        <li key={`b${i}`} className="text-zinc-500 line-through">
          – {l}
        </li>
      ))}
      {after.map((l, i) => (
        <li key={`a${i}`} className="w-fit rounded-sm bg-green-500/15 px-1 text-zinc-900 dark:text-zinc-100">
          – {l}
        </li>
      ))}
    </ul>
  );
}
