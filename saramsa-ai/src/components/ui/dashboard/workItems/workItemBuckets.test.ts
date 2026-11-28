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

  test('says comments unless every quote has a known author', () => {
    expect(evidenceLabel([quote(), quote(null), quote('ana')])).toBe('comments say this');
    expect(evidenceLabel([quote(' ')])).toBe('comment says this');
    expect(evidenceLabel([])).toBe('comments say this');
  });

  test('says customers when every author is known', () => {
    expect(evidenceLabel([quote('ana'), quote('ben')])).toBe('customers said this');
    expect(evidenceLabel([quote('ana')])).toBe('customer said this');
  });
});
