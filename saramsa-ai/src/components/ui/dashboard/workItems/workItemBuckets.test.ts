import { describe, expect, test } from 'vitest';
import type { WorkItem } from '@/types/api';
import {
  bucketOf,
  commentCount,
  customerCountOf,
  customersLabel,
  evidenceLabel,
  impactScoreOf,
  joinCriteria,
  priorityNumber,
  splitBuckets,
  splitCriteria,
  sortByImpact,
} from './workItemBuckets';

const item = (over: Partial<WorkItem>) => ({ status: 'pending', pushStatus: 'not_pushed', ...over }) as WorkItem;

describe('bucketOf', () => {
  test('pending and approved items that are not pushed are to send', () => {
    expect(bucketOf(item({ status: 'pending' }))).toBe('todo');
    expect(bucketOf(item({ status: 'approved' }))).toBe('todo');
    expect(bucketOf(item({ status: 'approved', pushStatus: 'failed' }))).toBe('todo');
  });

  test('snoozed items have their own list', () => {
    expect(bucketOf(item({ status: 'snoozed' }))).toBe('snoozed');
  });

  test('pushed items are sent, dismissed are removed, merged are hidden', () => {
    expect(bucketOf(item({ status: 'approved', pushStatus: 'pushed' }))).toBe('sent');
    expect(bucketOf(item({ status: 'dismissed' }))).toBe('removed');
    expect(bucketOf(item({ status: 'merged' }))).toBeNull();
  });
});

describe('acceptance criteria lines', () => {
  test('split strips list markers and blank lines; join is one per line', () => {
    expect(splitCriteria('- First\n\n2) Second\n• Third\nPlain')).toEqual(['First', 'Second', 'Third', 'Plain']);
    expect(joinCriteria(['A ', '', ' B'])).toBe('A\nB');
    expect(splitCriteria('')).toEqual([]);
  });
});

describe('evidenceLabel', () => {
  const quote = (author?: string | null) => ({ feedbackItemId: 'f', quote: 'q', attributes: {}, author });

  test('counts comments unless every quote has a known author', () => {
    expect(evidenceLabel([quote(), quote(null), quote('ana')])).toEqual({ count: 3, label: 'comments say this' });
    expect(evidenceLabel([quote(' ')])).toEqual({ count: 1, label: 'comment says this' });
    expect(evidenceLabel([])).toEqual({ count: 0, label: 'comments say this' });
  });

  test('counts distinct customers when every author is known', () => {
    expect(evidenceLabel([quote('ana'), quote('ben')])).toEqual({ count: 2, label: 'customers say this' });
    expect(evidenceLabel([quote('ana')])).toEqual({ count: 1, label: 'customer says this' });
  });

  test('one customer with several comments is one customer, whatever the case', () => {
    expect(evidenceLabel([quote('Ana'), quote('ana '), quote('ANA')])).toEqual({ count: 1, label: 'customer says this' });
    expect(evidenceLabel([quote('ana'), quote('Ana'), quote('ben')])).toEqual({ count: 2, label: 'customers say this' });
  });
});

describe('priority order', () => {
  const ev = (n: number) => Array.from({ length: n }, (_, i) => ({ feedbackItemId: `f${i}`, quote: 'q', attributes: {} }));

  test('priority number: 1 is critical, 4 is low', () => {
    expect(priorityNumber('critical')).toBe(1);
    expect(priorityNumber('high')).toBe(2);
    expect(priorityNumber('medium')).toBe(3);
    expect(priorityNumber('low')).toBe(4);
  });

  test('comment count includes folded duplicates', () => {
    expect(commentCount(item({ evidence: [{ feedbackItemId: 'a', quote: 'q', attributes: {}, duplicates: 2 }] }))).toBe(3);
  });

  test('without impact scores, buckets sort by priority, then by customers', () => {
    const items = [
      item({ id: 'low', priority: 'low', evidence: ev(9) }),
      item({ id: 'high-1', priority: 'high', evidence: ev(1) }),
      item({ id: 'high-5', priority: 'high', evidence: ev(5) }),
      item({ id: 'crit', priority: 'critical', evidence: ev(0) }),
    ];
    expect(splitBuckets(items).todo.map((i) => i.id)).toEqual(['crit', 'high-5', 'high-1', 'low']);
  });
});

describe('impact', () => {
  const quote = (feedbackItemId: string, over: object = {}) => ({ feedbackItemId, quote: 'q', attributes: {}, ...over });

  test('customer count comes from the API when present', () => {
    expect(customerCountOf(item({ customerCount: 12, evidence: [quote('a')] }))).toBe(12);
    expect(customerCountOf(item({ customerCount: 0, evidence: [quote('a')] }))).toBe(0);
  });

  test('without it, distinct feedback ids across quotes and their folded-in copies', () => {
    const evidence = [quote('a', { duplicateIds: ['b', 'c'] }), quote('b', { duplicateIds: ['d'] }), quote('a')];
    expect(customerCountOf(item({ evidence }))).toBe(4);
    // Evidence saved before duplicateIds existed only has the count.
    expect(customerCountOf(item({ evidence: [quote('a', { duplicates: 2 })] }))).toBe(3);
    expect(customerCountOf(item({ evidence: [] }))).toBe(0);
  });

  test('labels are singular for one customer', () => {
    expect(customersLabel(1)).toBe('1 customer');
    expect(customersLabel(12)).toBe('12 customers');
    expect(customersLabel(0)).toBe('0 customers');
  });

  test('impact score falls back to the priority score, then 0', () => {
    expect(impactScoreOf(item({ impactScore: 7.5, priorityBreakdown: { explanation: '', score: 3 } }))).toBe(7.5);
    expect(impactScoreOf(item({ priorityBreakdown: { explanation: '', score: 3 } }))).toBe(3);
    expect(impactScoreOf(item({ priorityBreakdown: null }))).toBe(0);
  });

  test('impact order: priority, then impact score, then customers, then the original order', () => {
    const items = [
      item({ id: 'low-big', priority: 'low', impactScore: 99, customerCount: 50 }),
      item({ id: 'high-a', priority: 'high', impactScore: 5, customerCount: 3 }),
      item({ id: 'high-b', priority: 'high', impactScore: 9, customerCount: 1 }),
      item({ id: 'high-c', priority: 'high', impactScore: 5, customerCount: 8 }),
      item({ id: 'high-d', priority: 'high', impactScore: 5, customerCount: 3 }),
      item({ id: 'crit', priority: 'critical', impactScore: 0, customerCount: 0 }),
    ];
    expect(sortByImpact(items).map((i) => i.id)).toEqual(['crit', 'high-b', 'high-c', 'high-a', 'high-d', 'low-big']);
    expect(splitBuckets(items).todo.map((i) => i.id)).toEqual(['crit', 'high-b', 'high-c', 'high-a', 'high-d', 'low-big']);
  });
});
