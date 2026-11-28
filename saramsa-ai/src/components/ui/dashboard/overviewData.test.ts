import { describe, test, expect } from 'vitest'
import { sortFeaturesByPain } from './overviewData'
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

describe('countCsvRows', () => {
  test('skips the header and blank lines, keeps quoted line breaks in one row', () => {
    expect(countCsvRows('comment\n"one,\nstill one"\r\ntwo\n\nthree\n')).toBe(3)
    expect(countCsvRows('comment')).toBe(0)
  })
})
