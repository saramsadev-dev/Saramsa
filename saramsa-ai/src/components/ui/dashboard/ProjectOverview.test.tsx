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
