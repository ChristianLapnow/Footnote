import { useEffect, useState } from 'react'
import { getHealth } from '../api'

type Status = 'waking' | 'ready' | 'unreachable'

const MESSAGES: Record<Status, string> = {
  waking: 'Waking the server…',
  ready: 'Server ready',
  unreachable: 'Can’t reach the server. Reload to try again.',
}

/**
 * Calls the API's health check as soon as the page loads.
 *
 * The hosted API shuts down when nobody is using it, and the first request
 * starts it again. Sending that request now means the server is usually awake
 * by the time the visitor has typed a ticker.
 */
export function ServerStatus() {
  const [status, setStatus] = useState<Status>('waking')

  useEffect(() => {
    let ignore = false // set when the component is removed before the answer arrives
    getHealth()
      .then(() => {
        if (!ignore) setStatus('ready')
      })
      .catch(() => {
        if (!ignore) setStatus('unreachable')
      })
    return () => {
      ignore = true
    }
  }, [])

  return (
    <p className={`server-status server-status--${status}`} role="status">
      {MESSAGES[status]}
    </p>
  )
}
