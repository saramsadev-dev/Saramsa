import { describe, test, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { apiErrorMeta, BILLING_HREF, isQuotaExceeded, quotaReason } from './quota'
import { QuotaNotice } from '@/components/ui/QuotaNotice'

const quota429 = (kind: string) => ({
  response: { status: 429, data: { error: { code: 'quota_exceeded', message: 'Monthly limit reached (5/5).', details: { kind } } } },
})

describe('quota helpers', () => {
  test('read the code and limit kind from the error body, or from apiRequest-decorated fields', () => {
    expect(apiErrorMeta(quota429('llm_tokens'))).toEqual({ apiCode: 'quota_exceeded', quotaKind: 'llm_tokens' })
    expect(apiErrorMeta({ apiCode: 'quota_exceeded', apiDetails: { kind: 'work_item_generation' } })).toEqual({
      apiCode: 'quota_exceeded',
      quotaKind: 'work_item_generation',
    })
    expect(apiErrorMeta(new Error('boom'))).toEqual({ apiCode: undefined, quotaKind: undefined })
    expect(apiErrorMeta(null)).toEqual({ apiCode: undefined, quotaKind: undefined })
    expect(isQuotaExceeded(quota429('analysis'))).toBe(true)
    expect(isQuotaExceeded({ apiCode: 'conflict' })).toBe(false)
  })

  test('the reason names the limit without parsing the message', () => {
    expect(quotaReason('llm_tokens')).toMatch(/AI token budget/)
    expect(quotaReason(undefined)).toMatch(/AI token budget/)
    expect(quotaReason('work_item_generation')).toMatch(/work item generation limit/)
    expect(quotaReason('analysis')).toMatch(/analysis limit/)
  })

  test('QuotaNotice explains calmly and links to Billing', () => {
    render(<QuotaNotice what="Work items" />)
    expect(screen.getByRole('status')).toHaveTextContent(
      "Work items weren't generated: this month's AI token budget is used up. See Billing.",
    )
    expect(screen.getByRole('link', { name: 'See Billing' })).toHaveAttribute('href', BILLING_HREF)
  })
})
