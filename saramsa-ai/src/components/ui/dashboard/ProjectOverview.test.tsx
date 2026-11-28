import { describe, test, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

import { ProjectOverview } from './ProjectOverview'

const analysis = (notFeedback: number) => ({
  id: 'run-1',
  projectId: 'p1',
  analysisData: {
    overall: { positive: 40, negative: 40, neutral: 20 },
    counts: { total: 500, positive: 200, negative: 200, neutral: 100, notFeedback },
    features: [],
    positive_keywords: [],
    negative_keywords: [],
  },
})

describe('ProjectOverview Comments tile', () => {
  test('notes the comments skipped as not feedback', () => {
    render(<ProjectOverview analysis={analysis(17) as any} workItems={[]} comments={null} onFeatureClick={vi.fn()} />)
    expect(screen.getAllByText('500').length).toBeGreaterThan(0)
    expect(screen.getByText('17 skipped as not feedback')).toBeTruthy()
  })

  test('says nothing when every comment was feedback', () => {
    render(<ProjectOverview analysis={analysis(0) as any} workItems={[]} comments={null} onFeatureClick={vi.fn()} />)
    expect(screen.queryByText(/skipped as not feedback/)).toBeNull()
  })
})

const feature = (featureId: string, name: string, negative: number) => ({
  featureId,
  name,
  description: '',
  sentiment: { positive: 100 - negative, negative, neutral: 0 },
  sentiment_counts: { positive: 1, negative: negative ? 1 : 0, neutral: 0 },
  keywords: [],
  comment_count: 2,
})

type Analysis = Parameters<typeof ProjectOverview>[0]['analysis']

describe('ProjectOverview feature table and word cloud', () => {
  const withFeatures = {
    ...analysis(0),
    analysisData: {
      ...analysis(0).analysisData,
      features: [feature('a', 'Search', 0), feature('b', 'Billing', 50)],
      negative_keywords: ['slow', 'crash'],
      positive_keywords: ['fast'],
    },
  } as unknown as Analysis

  test('a 0% negative share is muted, a real one is red', () => {
    render(<ProjectOverview analysis={withFeatures} workItems={[]} comments={['slow slow crash fast']} onFeatureClick={vi.fn()} />)
    const zero = screen.getByRole('button', { name: /Search/ }).querySelector(':scope > span:last-child')!
    expect(zero).toHaveTextContent('0%')
    expect(zero.className).toContain('text-zinc-500')
    expect(zero.className).not.toContain('text-red')
    const fifty = screen.getByRole('button', { name: /Billing/ }).querySelector(':scope > span:last-child')!
    expect(fifty.className).toContain('text-red-700')
  })

  test('the smallest word-cloud words are at least 13px and 85% opaque', () => {
    render(<ProjectOverview analysis={withFeatures} workItems={[]} comments={['slow slow crash fast']} onFeatureClick={vi.fn()} />)
    for (const word of ['slow', 'crash', 'fast']) {
      const el = screen.getByTitle(new RegExp(`^${word}`))
      expect(parseFloat(el.style.fontSize)).toBeGreaterThanOrEqual(13)
      expect(parseFloat(el.style.opacity)).toBeGreaterThanOrEqual(0.85)
    }
  })
})
