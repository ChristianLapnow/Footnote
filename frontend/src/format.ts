// Small functions that turn API values into the words shown on the page.

const LONG_DATE = new Intl.DateTimeFormat('en-US', { dateStyle: 'long', timeZone: 'UTC' })

/** "2024-09-28" becomes "September 28, 2024". */
export function formatDate(isoDate: string): string {
  // JavaScript reads a bare date as midnight UTC. Formatting it in UTC too keeps
  // it from showing as the day before for readers west of Greenwich.
  return LONG_DATE.format(new Date(isoDate))
}

/** "2026-12-31T02:30:00Z" becomes "December 30, 2026" in New York: the day the reader had. */
export function formatDay(moment: string): string {
  return new Date(moment).toLocaleDateString('en-US', { dateStyle: 'long' })
}

const FORM_NAMES: Record<string, string> = {
  '10-K': 'Annual report',
  '10-Q': 'Quarterly report',
}

/** "10-K" becomes "Annual report (10-K)". */
export function formLabel(formType: string): string {
  const name = FORM_NAMES[formType]
  return name ? `${name} (${formType})` : formType
}

/** The year or quarter a report covers, or "" when the SEC gave no end date. */
export function periodLabel(formType: string, periodEnd: string | null): string {
  if (!periodEnd) return ''
  const span = formType === '10-K' ? 'Year' : 'Quarter'
  return `${span} ended ${formatDate(periodEnd)}`
}

/** "Apple Inc., Annual report (10-K), Year ended September 28, 2024". */
export function reportName(report: {
  company_name: string
  form_type: string
  period_end: string | null
}): string {
  const period = periodLabel(report.form_type, report.period_end)
  return [report.company_name, formLabel(report.form_type), period].filter(Boolean).join(', ')
}

/** "Item 1A. Risk Factors", or just the title for a part without a number. */
export function sectionHeading(section: { item: string; title: string }): string {
  return section.item ? `${section.item}. ${section.title}` : section.title
}
