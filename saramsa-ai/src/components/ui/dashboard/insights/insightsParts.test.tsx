import '@testing-library/jest-dom/vitest'
import { describe, expect, test } from 'vitest'
import { render, screen } from '@testing-library/react'

import { KeywordClouds, cloudWords } from './KeywordClouds'
import { FeatureBarTooltip, donutData, featureBarData } from './SentimentCharts'
import { topFeatures } from './SummaryCards'
import { sortFeaturesByComments } from './FeatureSentimentList'
import { storyStatusLabel } from './useFeatureUserStories'
import { makeAnalysisData, makeRun, makeWorkItem } from './insightsFixtures'

const features = makeAnalysisData(makeRun()).analysisData.features

describe('topFeatures', () => {
  test('ranks by the sentiment count, not the share, and leaves out zero', () => {
    expect(topFeatures(features, 'positive')).toEqual(['Customer Service', 'Click & Collect', 'Delivery & Couriers'])
    expect(topFeatures(features, 'negative', 5)).toEqual([
      'Returns & Refunds',
      'Delivery & Couriers',
      'Customer Service',
      'Click & Collect',
    ])
    expect(topFeatures([], 'positive')).toEqual([])
  })
})

describe('sortFeaturesByComments', () => {
  test('most comments first', () => {
    expect(sortFeaturesByComments(features).map((f) => f.comment_count)).toEqual([150, 136, 119, 40, 10])
  })
})

describe('chart data', () => {
  test('bars carry shares in percent and the counts behind them', () => {
    const [service] = featureBarData(sortFeaturesByComments(features), (f) => f.name)
    expect(service).toMatchObject({
      name: 'Customer Service',
      positive: 20,
      neutral: 13,
      negative: 67,
      counts: { positive: 30, neutral: 20, negative: 100 },
    })
  })

  test('donut follows the selection and falls back to the run totals', () => {
    const totals = { items: 519, positive: 57, negative: 343, neutral: 119, notFeedback: 0 }
    expect(donutData(features, [], totals)).toEqual({
      counts: { positive: 57, neutral: 119, negative: 343, mixed: 0, none: 0 },
      comments: 519,
      selectedCount: 0,
    })
    expect(donutData(features, ['click', 'sizing'], totals)).toEqual({
      counts: { positive: 30, neutral: 15, negative: 5, mixed: 0, none: 0 },
      comments: 50,
      selectedCount: 2,
    })
  })

  test('mixed and no-opinion feedback have their own slices and count toward the denominator', () => {
    const totals = { items: 10, positive: 2, negative: 3, neutral: 1, mixed: 3, none: 1, notFeedback: 0 }
    expect(donutData([], [], totals).counts).toEqual({ positive: 2, negative: 3, neutral: 1, mixed: 3, none: 1 })
  })

  test('the bar tooltip shows each share with its comment count', () => {
    const [service] = featureBarData(sortFeaturesByComments(features), (f) => f.name)
    render(<FeatureBarTooltip active label="Customer Service" payload={[{ payload: service }]} />)
    expect(screen.getByText('Customer Service')).toBeInTheDocument()
    expect(screen.getByText('20% (30)')).toBeInTheDocument()
    expect(screen.getByText('13% (20)')).toBeInTheDocument()
    expect(screen.getByText('67% (100)')).toBeInTheDocument()
  })

  test('no tooltip when inactive', () => {
    const { container } = render(<FeatureBarTooltip active={false} payload={[]} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('keyword clouds', () => {
  test('top 9, deduped, biggest word in the middle', () => {
    const words = cloudWords(['a', 'b', 'b', 'c', ' ', 'd', 'e', 'f', 'g', 'h', 'i', 'j'].map((text, i) => ({ text, count: 12 - i })))
    expect(words).toHaveLength(9)
    expect(words.map((w) => w.text)).not.toContain('j')
    const biggest = words.reduce((m, w) => (w.weight > m.weight ? w : m))
    expect(biggest.text).toBe('a')
    expect(words.indexOf(biggest)).toBe(4)
  })

  test('size follows feature-specific sentiment counts', () => {
    const words = cloudWords([{ text: 'rare', count: 1 }, { text: 'common', count: 8 }])
    expect(words.find((w) => w.text === 'common')!.weight).toBeGreaterThan(words.find((w) => w.text === 'rare')!.weight)
    const feature = { ...features[0], name: 'Checkout', sentiment_counts: { positive: 2, negative: 1, neutral: 0, mixed: 3 } }
    render(<KeywordClouds features={[feature]} />)
    expect(screen.getByRole('listitem', { name: 'Checkout, 2 feedback records' })).toBeInTheDocument()
    expect(screen.getByRole('listitem', { name: 'Checkout, 1 feedback record' })).toBeInTheDocument()
    expect(screen.getByRole('listitem', { name: 'Checkout, 3 feedback records' })).toBeInTheDocument()
    expect(screen.getByText(/Unmatched comments are not shown/)).toBeInTheDocument()
  })
})

describe('storyStatusLabel', () => {
  test('Draft, Sent, Snoozed, Removed; merged stories are hidden', () => {
    expect(storyStatusLabel(makeWorkItem({}))).toBe('Draft')
    expect(storyStatusLabel(makeWorkItem({ status: 'approved' }))).toBe('Draft')
    expect(storyStatusLabel(makeWorkItem({ status: 'approved', pushStatus: 'pushed' }))).toBe('Sent')
    expect(storyStatusLabel(makeWorkItem({ status: 'snoozed' }))).toBe('Snoozed')
    expect(storyStatusLabel(makeWorkItem({ status: 'dismissed' }))).toBe('Removed')
    expect(storyStatusLabel(makeWorkItem({ status: 'merged' }))).toBeNull()
  })
})
