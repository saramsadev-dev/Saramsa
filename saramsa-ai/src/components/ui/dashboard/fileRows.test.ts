import { describe, test, expect } from 'vitest'
import { countCsvRows } from './fileRows'

describe('countCsvRows', () => {
  test('skips the header and blank lines, keeps quoted line breaks in one row', () => {
    expect(countCsvRows('comment\n"one,\nstill one"\r\ntwo\n\nthree\n')).toBe(3)
    expect(countCsvRows('comment')).toBe(0)
  })
})
