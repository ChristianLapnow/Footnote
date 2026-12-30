// What the two comparison pages share about annual reports.

import type { Company, Filing } from './types'

/** The fiscal year a report covers: the year its period ended, or failing that the year it was filed. */
export function yearOf(report: { period_end: string | null; filing_date: string }): string {
  return (report.period_end ?? report.filing_date).slice(0, 4)
}

/** The company's annual reports, newest first. Quarterly reports carry no full Risk Factors. */
export function annualReports(company: Company): Filing[] {
  return company.filings
    .filter((filing) => filing.form_type === '10-K')
    .sort((a, b) => (b.period_end ?? b.filing_date).localeCompare(a.period_end ?? a.filing_date))
}

/** A report id from the address, or null when the address has none that makes sense. */
export function idFrom(value: string | null): number | null {
  const id = Number(value)
  return value !== null && Number.isInteger(id) && id > 0 ? id : null
}
