import { describe, expect, test } from 'vitest'
import { tabFromQuery } from './tabs'
import { isEmail, splitEmails } from './MembersSection'
import { resetDate } from './BillingSection'

const tab = (query: string, canSeePrompts = false) => tabFromQuery(new URLSearchParams(query), canSeePrompts)

describe('settings tabs', () => {
  test('current tab values open their tab', () => {
    for (const key of ['account', 'workspace', 'members', 'billing', 'sources', 'tools']) {
      expect(tab(`tab=${key}`)).toBe(key)
    }
  })

  test('links from before the redesign still land on the right tab', () => {
    expect(tab('tab=general')).toBe('account')
    expect(tab('tab=profile')).toBe('account')
    expect(tab('tab=integrations')).toBe('tools')
    expect(tab('')).toBe('account')
    expect(tab('tab=nonsense')).toBe('account')
  })

  test('the Slack install callback opens Feedback sources', () => {
    expect(tab('slack_connected=true')).toBe('sources')
    expect(tab('slack_error=access_denied')).toBe('sources')
  })

  test('prompts only opens when allowed', () => {
    expect(tab('tab=prompts')).toBe('account')
    expect(tab('tab=prompts', true)).toBe('prompts')
  })
})

describe('invite emails', () => {
  test('splits on commas, semicolons and whitespace, lower-cases and de-duplicates', () => {
    expect(splitEmails(' Maya@Acme.com, tom@acme.com;\nmaya@acme.com  lee@acme.com ,, ')).toEqual([
      'maya@acme.com',
      'tom@acme.com',
      'lee@acme.com',
    ])
  })

  test('flags malformed addresses', () => {
    expect(isEmail('maya@acme.com')).toBe(true)
    expect(isEmail('maya@acme')).toBe(false)
    expect(isEmail('maya')).toBe(false)
  })
})

describe('usage reset date', () => {
  test('is the first of the next month, rolling over the year', () => {
    expect(resetDate('2026-11')).toBe('Dec 1')
    expect(resetDate('2026-12')).toBe('Jan 1')
    expect(resetDate('bad')).toBeNull()
  })
})
