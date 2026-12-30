import { yearOf } from '../reports'
import type { Filing } from '../types'

/** The options of a select that offers annual reports. */
export function ReportOptions({ reports }: { reports: Filing[] }) {
  return reports.map((report) => (
    <option key={report.id} value={report.id}>
      {yearOf(report)} annual report{report.status === 'ready' ? '' : ' (not processed yet)'}
    </option>
  ))
}
