import { describe, test, expect } from 'vitest'
import { buildCloudWords, countKeywordMentions, sortFeaturesByPain, trendDelta } from './overviewData'
import { countCsvRows } from './fileRows'
import type { FeatureSentiment } from '@/types/analysis'

const feature = (featureId: string, count: number, negative: number): FeatureSentiment => ({
  featureId, name: featureId, description: '', keywords: [], comment_count: count,
  sentiment: { positive: 0, neutral: 0, negative: 0 },
  sentiment_counts: { positive: count - negative, neutral: 0, negative },
})

describe('sortFeaturesByPain', () => {
  test('most negative comments first, mentions break ties', () => {
    const sorted = sortFeaturesByPain([feature('a', 100, 10), feature('b', 50, 30), feature('c', 80, 30)])
    expect(sorted.map((f) => f.featureId)).toEqual(['c', 'b', 'a'])
  })
})

describe('countKeywordMentions', () => {
  test('matches whole words and phrases the way the backend tokenises', () => {
    const counts = countKeywordMentions(['apply code', 'card', 'declined'], [
      'Could not apply a code at checkout!',
      'Card declined twice.',
      'Discard the cart',
      'CARD got DECLINED',
    ])
    expect(counts.get('apply code')).toBe(1)
    expect(counts.get('card')).toBe(2)
    expect(counts.get('declined')).toBe(2)
  })
})

describe('buildCloudWords', () => {
  test('dedupes across lists, keeps tone, puts the biggest word in the middle', () => {
    const comments = ['slow slow', 'slow checkout', 'fast search', 'slow again', 'fast']
    const words = buildCloudWords(['slow', 'search'], ['fast', 'search'], comments)
    expect(words.map((w) => w.text).sort()).toEqual(['fast', 'search', 'slow'])
    expect(words.find((w) => w.text === 'search')?.tone).toBe('negative')
    expect(words.find((w) => w.text === 'slow')?.count).toBe(3)
    expect(words[1].text).toBe('slow')
  })
})

describe('trendDelta', () => {
  test('null with fewer than two runs, else the rounded change of the last two', () => {
    expect(trendDelta([{ runId: 'a', date: '', negative: 40 }])).toBeNull()
    expect(trendDelta([
      { runId: 'a', date: '', negative: 31.2 },
      { runId: 'b', date: '', negative: 46.4 },
    ])).toBe(15)
  })
})

describe('countCsvRows', () => {
  test('skips the header and blank lines, keeps quoted line breaks in one row', () => {
    expect(countCsvRows('comment\n"one,\nstill one"\r\ntwo\n\nthree\n')).toBe(3)
    expect(countCsvRows('comment')).toBe(0)
  })
})
