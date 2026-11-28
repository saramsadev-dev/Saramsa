import { describe, test, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { AnalysisRunItem } from './AnalysisRunItem'

const entry = (over: any = {}) => ({
  id: 'e1', name: 'App Store export', analysis_date: '2026-11-20T10:00:00Z', comments_count: 1284, positive_pct: 50, status: 'completed', ...over,
})
const props = (over: any = {}) => ({
  entry: entry(), isActive: false, onClick: vi.fn(), onRename: vi.fn(), onDelete: vi.fn().mockResolvedValue(undefined), index: 0, ...over,
})

describe('AnalysisRunItem', () => {
  test('shows the name and comment count', () => {
    render(<AnalysisRunItem {...props()} />)
    expect(screen.getByText('App Store export')).toBeTruthy()
    expect(screen.getByText('1,284')).toBeTruthy()
  })

  test('with a known skipped count, shows the feedback count like the overview tile', () => {
    render(<AnalysisRunItem {...props({ entry: entry({ comments_count: 517, skipped_count: 17 }) })} />)
    expect(screen.getByText('500')).toBeTruthy()
    expect(screen.getByText(/\(\+17 skipped\)/)).toBeTruthy()
  })

  test('a failed run says Failed', () => {
    render(<AnalysisRunItem {...props({ entry: entry({ status: 'failed' }) })} />)
    expect(screen.getByText(/^failed$/i)).toBeTruthy()
  })

  test('rename from the menu calls onRename with the new name', async () => {
    const onRename = vi.fn()
    render(<AnalysisRunItem {...props({ onRename })} />)
    await userEvent.click(screen.getByRole('button', { name: /actions for/i }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Rename' }))
    const input = screen.getByRole('textbox', { name: /analysis name/i })
    await userEvent.clear(input)
    await userEvent.type(input, 'Q4 survey{Enter}')
    expect(onRename).toHaveBeenCalledWith('e1', 'Q4 survey')
  })

  test('delete asks for confirmation, then calls onDelete', async () => {
    const onDelete = vi.fn().mockResolvedValue(undefined)
    render(<AnalysisRunItem {...props({ onDelete })} />)
    await userEvent.click(screen.getByRole('button', { name: /actions for/i }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Delete' }))
    expect(onDelete).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(onDelete).toHaveBeenCalledWith('e1')
  })

  test('a running run offers Cancel instead of rename/delete', async () => {
    const onCancel = vi.fn().mockResolvedValue(undefined)
    render(<AnalysisRunItem {...props({ entry: entry({ id: 'analyzing_1', status: 'analyzing', task_id: 'run-1' }), onCancel })} />)
    expect(screen.getByText('Analysing')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: /actions for/i }))
    expect(screen.queryByRole('menuitem', { name: 'Rename' })).toBeNull()
    await userEvent.click(screen.getByRole('menuitem', { name: 'Cancel' }))
    expect(onCancel).toHaveBeenCalledWith('analyzing_1', 'run-1')
  })
})
