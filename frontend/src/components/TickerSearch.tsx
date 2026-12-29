import { useId, useState } from 'react'
import { useNavigate } from 'react-router'

// The same rule the API applies, so an obvious typo is caught without a request.
const TICKER = /^[A-Z0-9.-]{1,10}$/

interface TickerSearchProps {
  label?: string
  button?: string
  initial?: string // what the box holds to start with, and again whenever this changes
  onFind?: (ticker: string) => void // what to do with the ticker, instead of opening its page
}

/** The search box: type a ticker, land on that company's page (or do what `onFind` says). */
export function TickerSearch({
  label = 'Ticker',
  button = 'Find filings',
  initial = '',
  onFind,
}: TickerSearchProps) {
  const navigate = useNavigate()
  const id = useId() // ties the label and the message to the input
  const [value, setValue] = useState(initial)
  const [problem, setProblem] = useState('')

  // The Back button can change `initial` while the box is on the page, and the box
  // must follow. Setting state here, not in an effect, never shows the old ticker.
  const [followed, setFollowed] = useState(initial)
  if (followed !== initial) {
    setFollowed(initial)
    setValue(initial)
    setProblem('')
  }

  function search() {
    const ticker = value.trim().toUpperCase()
    if (ticker === '') return
    if (!TICKER.test(ticker)) {
      setProblem('A ticker is 1 to 10 letters or digits, such as AAPL or BRK.B.')
      return
    }
    if (onFind) onFind(ticker)
    else navigate(`/company/${encodeURIComponent(ticker)}`)
  }

  return (
    <form
      className="ticker-search"
      onSubmit={(event) => {
        event.preventDefault() // stay on the page instead of reloading it
        search()
      }}
    >
      <label className="ticker-search__label" htmlFor={id}>
        {label}
      </label>
      <div className="ticker-search__controls">
        <input
          id={id}
          className="ticker-search__input"
          value={value}
          onChange={(event) => {
            setValue(event.target.value)
            setProblem('')
          }}
          autoCapitalize="characters"
          autoComplete="off"
          spellCheck={false}
          aria-invalid={problem !== ''}
          aria-describedby={problem ? `${id}-problem` : undefined}
        />
        <button className="button" type="submit">
          {button}
        </button>
      </div>
      {problem && (
        <p className="ticker-search__problem" id={`${id}-problem`} role="alert">
          {problem}
        </p>
      )}
    </form>
  )
}
