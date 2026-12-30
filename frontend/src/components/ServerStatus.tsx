export type Status = 'waking' | 'ready' | 'unreachable'

const MESSAGES: Record<Status, string> = {
  waking: 'Waking the server…',
  ready: 'Server ready',
  unreachable: 'Can’t reach the server. Reload to try again.',
}

/** What came of the health check that `Layout` makes, in words. */
export function ServerStatus({ status }: { status: Status }) {
  return (
    <p className={`server-status server-status--${status}`} role="status">
      {MESSAGES[status]}
    </p>
  )
}
