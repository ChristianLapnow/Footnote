import { expect, test } from 'vitest'
import { formatDate, formLabel, periodLabel, sectionHeading } from './format'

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
