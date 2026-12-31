import { afterEach, expect, test, vi } from 'vitest'
import { formatDate, formatDay, formLabel, periodLabel, reportName, sectionHeading } from './format'

test('formatDate writes an ISO date out in full, without shifting it by a time zone', () => {
  expect(formatDate('2024-09-28')).toBe('September 28, 2024')
  expect(formatDate('2025-01-01')).toBe('January 1, 2025')
})

test('formLabel explains the form type in plain words', () => {
  expect(formLabel('10-K')).toBe('Annual report (10-K)')
  expect(formLabel('10-Q')).toBe('Quarterly report (10-Q)')
})

test('periodLabel says which year or quarter a report covers', () => {
  expect(periodLabel('10-K', '2024-09-28')).toBe('Year ended September 28, 2024')
  expect(periodLabel('10-Q', '2024-12-28')).toBe('Quarter ended December 28, 2024')
  expect(periodLabel('10-K', null)).toBe('')
})

test('sectionHeading joins the item number and the title', () => {
  expect(sectionHeading({ item: 'Item 1A', title: 'Risk Factors' })).toBe('Item 1A. Risk Factors')
  expect(sectionHeading({ item: '', title: 'Cover page' })).toBe('Cover page')
})

afterEach(() => {
  vi.unstubAllEnvs()
})

test.each([
  ['America/New_York', 'December 30, 2026'],
  ['Europe/Berlin', 'December 31, 2026'],
])('a moment is shown as the day it was where the reader is: %s', (zone, day) => {
  vi.stubEnv('TZ', zone)

  expect(formatDay('2026-12-31T02:30:00Z')).toBe(day)
})

test.each([
  ['2024-09-28', 'Apple Inc., Annual report (10-K), Year ended September 28, 2024'],
  [null, 'Apple Inc., Annual report (10-K)'],
])('a report is named after its company, its kind and its period: %s', (period_end, name) => {
  const report = { company_name: 'Apple Inc.', form_type: '10-K', period_end }

  expect(reportName(report)).toBe(name)
})
