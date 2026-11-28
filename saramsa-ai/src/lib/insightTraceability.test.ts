import { describe, expect, test } from 'vitest'

import {
  getRelatedInsightsForWorkItem,
  getRelatedWorkItemsForInsight,
  isPositiveInsight,
  type TraceableWorkItem,
} from './insightTraceability'

const story = (over: Partial<TraceableWorkItem> = {}): TraceableWorkItem => ({
  id: 'wi1',
  title: 'Board view freezes when dragging cards between columns',
  description: 'Users report the board view lags and the feature feels broken for the team.',
  tags: ['board', 'performance'],
  featureArea: 'Board View',
  type: 'bug',
  ...over,
})

const PRAISE = 'The Reporting Dashboard and Onboarding Process are positive highlights, users praise how easy they are.'

describe('getRelatedInsightsForWorkItem', () => {
  test('a Board View story does not link to an insight about other features', () => {
    expect(getRelatedInsightsForWorkItem([PRAISE], story())).toEqual([])
    expect(getRelatedInsightsForWorkItem([PRAISE], story({ type: 'story' }))).toEqual([])
  })

  test('it links to an insight that names the story\'s feature', () => {
    const insight = 'Board View is the top complaint: dragging cards freezes the page for larger teams.'
    const [match] = getRelatedInsightsForWorkItem([PRAISE, insight], story())
    expect(match.item).toBe(insight)
    expect(match.matched).toEqual(expect.arrayContaining(['board', 'view']))
    expect(match.score).toBeGreaterThanOrEqual(2)
  })

  test('feature names match on whole words, case and plurals folded', () => {
    expect(getRelatedInsightsForWorkItem(['Complaints about BOARD-VIEWS keep growing.'], story())).toHaveLength(1)
    expect(getRelatedInsightsForWorkItem(['The keyboard overview is confusing.'], story())).toEqual([])
  })

  test('every significant term of the feature name must appear', () => {
    expect(getRelatedInsightsForWorkItem(['The board export is slow.'], story())).toEqual([])
  })

  test('generic words and stopwords never make a match', () => {
    const generic = 'The feature users want most is better support for the app and the product.'
    const item = story({ featureArea: '', title: 'Users want the feature in the app', tags: [] })
    expect(getRelatedInsightsForWorkItem([generic], item)).toEqual([])
  })

  test('without a feature, two key terms of the title or tags must appear', () => {
    const item = story({ featureArea: undefined, title: 'Checkout crashes on Android', tags: [] })
    expect(getRelatedInsightsForWorkItem(['Android checkout crashes are rising.'], item)).toHaveLength(1)
    expect(getRelatedInsightsForWorkItem(['Android ratings are stable.'], item)).toEqual([])
  })

  test('positive-highlight insights never link to bugs, but may link to other types', () => {
    const praise = 'Board View is a positive highlight: users praise the drag and drop.'
    expect(getRelatedInsightsForWorkItem([praise], story({ type: 'bug' }))).toEqual([])
    expect(getRelatedInsightsForWorkItem([praise], story({ type: 'feature' }))).toHaveLength(1)
  })

  test('nothing matching means no badge', () => {
    expect(getRelatedInsightsForWorkItem([], story())).toEqual([])
    expect(getRelatedInsightsForWorkItem(['', '   '], story())).toEqual([])
  })

  test('stronger matches come first and the limit applies', () => {
    const weak = 'Board View complaints rose this month.'
    const strong = 'Board View freezes when dragging cards between columns.'
    const res = getRelatedInsightsForWorkItem([weak, strong], story(), 1)
    expect(res.map((m) => m.item)).toEqual([strong])
  })
})

describe('getRelatedWorkItemsForInsight', () => {
  test('uses the same rules from the insight side', () => {
    const board = story()
    const reporting = story({ id: 'wi2', title: 'Add CSV export to reports', featureArea: 'Reporting Dashboard', type: 'feature', tags: [] })
    expect(getRelatedWorkItemsForInsight([board, reporting], PRAISE).map((m) => m.item.id)).toEqual(['wi2'])
  })
})

describe('isPositiveInsight', () => {
  test('recognises praise, not complaints that merely mention highlights', () => {
    expect(isPositiveInsight(PRAISE)).toBe(true)
    expect(isPositiveInsight('Onboarding is well-received by new teams.')).toBe(true)
    expect(isPositiveInsight('Users highlight that sync fails on Android.')).toBe(false)
  })
})
