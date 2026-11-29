import '@testing-library/jest-dom/vitest'
import { beforeAll, beforeEach, describe, expect, test, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

vi.mock('@/lib/apiRequest', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiRequest')>()),
  apiRequest: vi.fn(),
}))

import { apiRequest } from '@/lib/apiRequest'
import { InsightsTab } from './InsightsTab'
import { makeAnalysisData, makeRun, makeWorkItem } from './insightsFixtures'
import type { AnalysisRun } from '@/types/api'

const api = apiRequest as unknown as ReturnType<typeof vi.fn>

beforeAll(() => {
  // recharts' ResponsiveContainer needs it; jsdom has none.
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
  // jsdom lays nothing out, so recharts warns that the bar chart has no size.
  const warn = console.warn
  vi.spyOn(console, 'warn').mockImplementation((...args: unknown[]) => {
    if (typeof args[0] === 'string' && args[0].startsWith('The width(')) return
    warn(...args)
  })
})

const workItems = [
  makeWorkItem({
    id: 'w-sent',
    title: 'Faster replies',
    pushStatus: 'pushed',
    external: { provider: 'jira', id: '10012', key: 'SAR-12', url: 'https://acme.atlassian.net/browse/SAR-12' },
  }),
  makeWorkItem({ id: 'w-draft', title: 'Callback option' }),
  makeWorkItem({ id: 'w-removed', title: 'Chat bot', status: 'dismissed', dismissReason: 'not_relevant' }),
  makeWorkItem({ id: 'w-merged', title: 'Merged away', status: 'merged' }),
  makeWorkItem({ id: 'w-other-run', title: 'From another analysis', userStoryId: 'us-other' }),
]

function serve() {
  api.mockImplementation(async (method: string, path: string, params: { limit: number; offset: number; sentiment?: string; featureKey?: string }) => {
    if (method === 'get' && path === '/projects/p1/analysis-runs/run-1/extractions') {
      const total = 100
      const items = Array.from({ length: Math.min(params.limit, total - params.offset) }, (_, i) => ({
        feedbackItemId: `x-${params.offset + i}`,
        text: `${params.sentiment} extraction ${params.offset + i + 1}`,
        attributes: {},
        sentiment: params.sentiment,
        features: [],
        rationale: null,
        isFeedback: true,
        batchIndex: 0,
      }))
      return { data: { items, total, limit: params.limit, offset: params.offset } }
    }
    if (method === 'get' && path === '/projects/p1/user-stories') {
      return { data: { items: [{ id: 'us-1', analysisRunId: 'run-1' }], total: 1, limit: 200, offset: 0 } }
    }
    if (method === 'get' && path === '/projects/p1/work-items') {
      const items = workItems.filter((w) => w.featureKey === params.featureKey)
      return { data: { items, total: items.length, limit: params.limit, offset: params.offset } }
    }
    throw new Error(`unexpected ${method} ${path}`)
  })
}

beforeEach(() => {
  api.mockReset()
  serve()
})

function renderTab(run: AnalysisRun = makeRun(), onOpenUserStory = vi.fn()) {
  const analysisData = makeAnalysisData(run)
  const featureNames = Object.fromEntries(analysisData.analysisData.features.map((f) => [f.featureId, f.name]))
  const utils = render(
    <InsightsTab projectId="p1" run={run} analysisData={analysisData} featureNames={featureNames} onOpenUserStory={onOpenUserStory} />,
  )
  const rerenderRun = (next: AnalysisRun) =>
    utils.rerender(
      <InsightsTab
        projectId="p1"
        run={next}
        analysisData={makeAnalysisData(next)}
        featureNames={featureNames}
        onOpenUserStory={onOpenUserStory}
      />,
    )
  return { ...utils, rerenderRun, onOpenUserStory }
}

const rowNames = () =>
  screen.getAllByRole('button', { name: /^Show details of / }).map((b) => b.getAttribute('aria-label')!.replace('Show details of ', ''))

describe('summary cards', () => {
  test('match results.totals and list the top features by count, leaving out features with none', () => {
    renderTab()
    const total = screen.getByRole('region', { name: 'Total Comments' })
    expect(within(total).getByText('519')).toBeInTheDocument()
    expect(within(total).getByText('12 skipped as not feedback')).toBeInTheDocument()

    const positive = screen.getByRole('region', { name: 'Positive Comments' })
    expect(within(positive).getByText('57')).toBeInTheDocument()
    expect(within(positive).getByText('11% of comments')).toBeInTheDocument()
    // Customer Service and Click & Collect tie on 30; the one with more comments ranks first. Returns and Sizing have none.
    expect(within(positive).getByText('Top: Customer Service, Click & Collect, Delivery & Couriers')).toBeInTheDocument()

    const negative = screen.getByRole('region', { name: 'Negative Comments' })
    expect(within(negative).getByText('343')).toBeInTheDocument()
    expect(within(negative).getByText('Top: Returns & Refunds, Delivery & Couriers, Customer Service')).toBeInTheDocument()
  })

  test('no skipped note when every line was feedback', () => {
    const run = makeRun()
    run.results!.totals.notFeedback = 0
    renderTab(run)
    expect(screen.queryByText(/skipped as not feedback/)).toBeNull()
  })

  test('the old Features found / Work items tiles are gone', () => {
    renderTab()
    expect(screen.queryByText('Features found')).toBeNull()
    expect(screen.queryByText('Work items')).toBeNull()
  })
})

describe('feature level sentiments', () => {
  test('rows are sorted by comment count with the count beside the name', () => {
    renderTab()
    expect(rowNames()).toEqual(['Customer Service', 'Returns & Refunds', 'Delivery & Couriers', 'Click & Collect', 'Sizing & Fit'])
    expect(screen.getByText('(150)')).toBeInTheDocument()
  })

  test('the sentiment bar and the description tooltip are named for assistive tech', () => {
    renderTab()
    expect(screen.getAllByRole('img', { name: '20% positive, 67% negative, 13% neutral, 0% mixed, 0% none' }).length).toBe(1)
    expect(screen.getByRole('button', { name: 'About Customer Service' })).toHaveAccessibleDescription('Customer Service description')
  })

  test('expanding a row shows description, keywords, Positive | Negative columns and a collapsed Neutral', async () => {
    const user = userEvent.setup()
    renderTab()
    const toggle = screen.getByRole('button', { name: 'Show details of Customer Service' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    expect(screen.getByRole('button', { name: 'Hide details of Customer Service' })).toHaveAttribute('aria-expanded', 'true')

    expect(screen.getByText('Customer Service description')).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Keywords' })).getByText('customer service kw')).toBeInTheDocument()

    const positive = screen.getByRole('region', { name: 'Positive comments on Customer Service' })
    expect(within(positive).getByText('Positive (30)')).toBeInTheDocument()
    expect(within(positive).getAllByRole('listitem')).toHaveLength(10)
    const negative = screen.getByRole('region', { name: 'Negative comments on Customer Service' })
    expect(within(negative).getByText('Negative (100)')).toBeInTheDocument()
    expect(within(negative).getByText('service-neg comment 1')).toBeInTheDocument()

    const neutral = screen.getByRole('button', { name: 'Neutral (20)' })
    expect(neutral).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('service-neu comment 1')).toBeNull()
    await user.click(neutral)
    expect(neutral).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('service-neu comment 1')).toBeInTheDocument()
  })

  test('the row opens from the keyboard', async () => {
    const user = userEvent.setup()
    renderTab()
    const toggle = screen.getByRole('button', { name: 'Show details of Returns & Refunds' })
    toggle.focus()
    await user.keyboard('{Enter}')
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(document.getElementById(toggle.getAttribute('aria-controls')!)).toHaveTextContent('Returns & Refunds description')
    await user.keyboard(' ')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(document.getElementById(toggle.getAttribute('aria-controls')!)).toBeNull()
  })

  test('"Show all N comments" pages through the run extractions', async () => {
    const user = userEvent.setup()
    renderTab()
    await user.click(screen.getByRole('button', { name: 'Show details of Customer Service' }))
    const negative = screen.getByRole('region', { name: 'Negative comments on Customer Service' })
    await user.click(within(negative).getByRole('button', { name: 'Show all 100 comments' }))

    expect(api).toHaveBeenCalledWith('get', '/projects/p1/analysis-runs/run-1/extractions', {
      feature: 'service',
      sentiment: 'negative',
      isFeedback: true,
      limit: 20,
      offset: 0,
    })
    await within(negative).findByText('negative extraction 20')
    expect(within(negative).queryByText('service-neg comment 1')).toBeNull()

    await user.click(within(negative).getByRole('button', { name: 'Show more (20 of 100)' }))
    await within(negative).findByText('negative extraction 40')
    expect(api).toHaveBeenLastCalledWith('get', '/projects/p1/analysis-runs/run-1/extractions', expect.objectContaining({ offset: 20 }))
    expect(within(negative).getByRole('button', { name: 'Show more (40 of 100)' })).toBeInTheDocument()
  })

  test('user stories from this feature: only this run, status, tool key linked, click opens the story', async () => {
    const user = userEvent.setup()
    const { onOpenUserStory } = renderTab()
    await user.click(screen.getByRole('button', { name: 'Show details of Customer Service' }))

    await screen.findByRole('button', { name: 'Faster replies' })
    expect(api).toHaveBeenCalledWith('get', '/projects/p1/user-stories', { analysisRunId: 'run-1', limit: 200 })
    expect(api).toHaveBeenCalledWith('get', '/projects/p1/work-items', expect.objectContaining({ featureKey: 'service' }))

    const link = screen.getByRole('link', { name: 'SAR-12' })
    expect(link).toHaveAttribute('href', 'https://acme.atlassian.net/browse/SAR-12')
    expect(link).toHaveAttribute('target', '_blank')
    expect(screen.getByText('Sent')).toBeInTheDocument()
    expect(screen.getByText('Draft')).toBeInTheDocument()
    expect(screen.getByText('Removed')).toBeInTheDocument()
    expect(screen.queryByText('Merged away')).toBeNull()
    expect(screen.queryByText('From another analysis')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Callback option' }))
    expect(onOpenUserStory).toHaveBeenCalledWith('w-draft')
  })

  test('says so when a feature has no user stories yet', async () => {
    const user = userEvent.setup()
    renderTab()
    await user.click(screen.getByRole('button', { name: 'Show details of Sizing & Fit' }))
    expect(await screen.findByText('None yet')).toBeInTheDocument()
  })
})

describe('charts', () => {
  const donutTitle = () => screen.getByRole('region', { name: /^(Overall Sentiment Distribution|Sentiment Distribution \()/ })
  const centre = () => screen.getByTestId('donut-centre')

  test('the donut shows the comment count in its centre and the run mix', () => {
    renderTab()
    expect(within(donutTitle()).getByRole('heading')).toHaveTextContent('Overall Sentiment Distribution')
    expect(centre()).toHaveTextContent('519comments')
    const breakdown = screen.getByRole('list', { name: 'Overall Sentiment Distribution breakdown' })
    expect(breakdown).toHaveTextContent('Positive11%57')
    expect(breakdown).toHaveTextContent('Negative66%343')
  })

  test('the donut is one image named after its title, with the count and the mix', async () => {
    const user = userEvent.setup()
    renderTab()
    const donut = screen.getByRole('img', { name: /^Overall Sentiment Distribution: 519 comments, 11% positive, 66% negative, .*neutral, 0% mixed, 0% no opinion$/ })
    expect(donut).toHaveTextContent(/^519\s*comments$/)

    await user.click(screen.getByRole('button', { name: 'Select Delivery & Couriers for the charts' }))
    expect(screen.getByRole('img', { name: /^Sentiment Distribution \(1 Feature\): 119 comments, / })).toBeInTheDocument()
  })

  test('selecting features retitles the donut and sums their slices; the selection resets on another run', async () => {
    const user = userEvent.setup()
    const { rerenderRun } = renderTab()
    await user.click(screen.getByRole('button', { name: 'Select Delivery & Couriers for the charts' }))
    expect(screen.getByRole('button', { name: 'Select Delivery & Couriers for the charts' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(donutTitle()).getByRole('heading')).toHaveTextContent('Sentiment Distribution (1 Feature)')
    expect(centre()).toHaveTextContent('119comments')

    await user.click(screen.getByRole('button', { name: 'Select Returns & Refunds for the charts' }))
    expect(within(donutTitle()).getByRole('heading')).toHaveTextContent('Sentiment Distribution (2 Features)')
    expect(centre()).toHaveTextContent('255comments')
    const breakdown = screen.getByRole('list', { name: 'Sentiment Distribution (2 Features) breakdown' })
    expect(breakdown).toHaveTextContent('Positive2%5')
    expect(breakdown).toHaveTextContent('Neutral4%10')
    expect(breakdown).toHaveTextContent('Negative94%240')
    expect(screen.getByRole('status')).toHaveTextContent('2 selected for interactive charts: Returns & Refunds, Delivery & Couriers')

    // Same run re-rendered: the selection stays.
    rerenderRun(makeRun())
    expect(within(donutTitle()).getByRole('heading')).toHaveTextContent('Sentiment Distribution (2 Features)')

    rerenderRun(makeRun({ id: 'run-2', name: 'Analysis 2' }))
    expect(within(donutTitle()).getByRole('heading')).toHaveTextContent('Overall Sentiment Distribution')
    expect(centre()).toHaveTextContent('519comments')
    expect(screen.queryByRole('status')).toBeNull()
    expect(screen.getByRole('button', { name: 'Select Delivery & Couriers for the charts' })).toHaveAttribute('aria-pressed', 'false')
  })

  test('Clear drops the selection', async () => {
    const user = userEvent.setup()
    renderTab()
    await user.click(screen.getByRole('button', { name: 'Select Click & Collect for the charts' }))
    await user.click(screen.getByRole('button', { name: /^Clear the feature selected/ }))
    expect(within(donutTitle()).getByRole('heading')).toHaveTextContent('Overall Sentiment Distribution')
  })
})

describe('keyword clouds and footer', () => {
  test('shows feature-specific positive, negative and mixed themes', () => {
    renderTab()
    const positive = screen.getByRole('region', { name: 'Positive themes' })
    expect(within(positive).getAllByRole('listitem').length).toBeGreaterThan(0)
    expect(screen.getByRole('region', { name: 'Negative themes' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Mixed themes' })).toBeInTheDocument()
  })

  test('footer dates the analysis', () => {
    renderTab()
    expect(screen.getByText(/^Analysis from November 1, 2026 at \d\d:\d\d [AP]M$/)).toBeInTheDocument()
  })

  test('works off the UI-shape counts while the run has no results', () => {
    const run = makeRun()
    const analysisData = makeAnalysisData(run)
    render(
      <InsightsTab
        projectId="p1"
        run={{ ...run, results: null }}
        analysisData={analysisData}
        featureNames={{}}
        onOpenUserStory={vi.fn()}
      />,
    )
    expect(within(screen.getByRole('region', { name: 'Total Comments' })).getByText('519')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Feature topics by sentiment' })).toBeInTheDocument()
  })
})

describe('no client-side comment fetch', () => {
  test('rendering the tab calls no API until a row is opened', () => {
    renderTab()
    expect(api).not.toHaveBeenCalled()
  })
})



test('shows skipped comments on request with the non-feedback filter', async () => {
  const user = userEvent.setup()
  renderTab()
  await user.click(screen.getByRole('button', { name: '12 skipped as not feedback' }))
  await screen.findByRole('region', { name: 'Skipped comments' })
  await waitFor(() => expect(api).toHaveBeenCalledWith('get', '/projects/p1/analysis-runs/run-1/extractions',
    expect.objectContaining({ isFeedback: false, limit: 20, offset: 0 })))
})

test('shows unmapped comments without mixing in skipped comments', async () => {
  const user = userEvent.setup()
  const run = makeRun()
  run.results!.totals.unmapped = 40
  renderTab(run)
  await user.click(screen.getByRole('button', { name: '40 comments not matched to a feature' }))
  await screen.findByRole('region', { name: 'Unmapped comments' })
  await waitFor(() => expect(api).toHaveBeenCalledWith('get', '/projects/p1/analysis-runs/run-1/extractions',
    expect.objectContaining({ isFeedback: true, feature: 'none', limit: 20, offset: 0 })))
})

test('shows automatic assignments with evidence and no re-analysis action', async () => {
  const run = makeRun()
  run.results!.totals.unmapped = 0
  run.results!.gapReview = { reviewed: 9, total: 9, mapped: 9,
    topics: [{ name: 'Renewal reminders', evidence: { c1: 'Please remind me before renewal.' } }] }
  renderTab(run)
  await userEvent.click(screen.getByText('Automatic feature mapping'))
  expect(screen.getByText('9 of 9 previously unmatched comments mapped to features.')).toBeVisible()
  expect(screen.getByText('Please remind me before renewal.')).toBeVisible()
  expect(screen.queryByRole('button', { name: /re-analyze/i })).toBeNull()
})

test('opens suggested topics with their verified feedback and review coverage', async () => {
  const run = makeRun()
  run.results!.gapReview = {
    reviewed: 2, total: 3,
    topics: [{ name: 'Renewal reminders', evidence: { c1: 'Please remind me before renewal.' } }],
  }
  renderTab(run)
  await userEvent.click(screen.getByText('Suggested topics from unmatched feedback'))
  expect(screen.getByText('2 of 3 unmatched comments reviewed.')).toBeVisible()
  expect(screen.getByText('Renewal reminders')).toBeVisible()
  expect(screen.getByText('Please remind me before renewal.')).toBeVisible()
})

test('shows corrections even when every comment had a first-pass feature', async () => {
  const run = makeRun()
  run.results!.gapReview = {
    total: 0, reviewed: 0, mapped: 0, topics: [],
    tentativeTotal: 5, tentativeReviewed: 4, tentativeCorrected: 1,
    corrections: [{ name: 'Broker account sync', evidence: { c1: 'My broker link breaks.' } }],
  }
  renderTab(run)
  await userEvent.click(screen.getByText('Automatic feature mapping'))
  expect(screen.getByText('4 of 5 tentative assignments reviewed. 1 corrected.')).toBeVisible()
  expect(screen.getByText('My broker link breaks.')).toBeVisible()
  expect(screen.queryByText(/previously unmatched comments mapped/)).toBeNull()
})

test('shows recurring issue evidence separately from feature-topic frequencies', async () => {
  const run = makeRun()
  const feature = run.results!.features[0]
  run.results!.recurringPatterns = [{ label: 'Orders arrive cold', featureKey: feature.key, sentiment: 'negative',
    evidence: { a: 'The order was cold on arrival.', b: 'Our meal arrived cold.' } }]
  renderTab(run)
  await userEvent.click(screen.getByText('Orders arrive cold'))
  expect(screen.getByText('2 cited comments', { exact: false })).toBeVisible()
  expect(screen.getByText('Our meal arrived cold.')).toBeVisible()
})
