import { describe, expect, test } from 'vitest';
import type { WorkItem } from '@/types/api';
import { bucketOf, evidenceLabel, joinCriteria, splitCriteria } from './workItemBuckets';

const item = (over: Partial<WorkItem>) => ({ status: 'pending', pushStatus: 'not_pushed', ...over }) as WorkItem;

describe('bucketOf', () => {
  test('pending, approved and snoozed items that are not pushed are to send', () => {
    expect(bucketOf(item({ status: 'pending' }))).toBe('todo');
    expect(bucketOf(item({ status: 'approved' }))).toBe('todo');
    expect(bucketOf(item({ status: 'snoozed' }))).toBe('todo');
    expect(bucketOf(item({ status: 'approved', pushStatus: 'failed' }))).toBe('todo');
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
