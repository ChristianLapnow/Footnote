import { Link } from 'react-router'
import { TickerSearch } from '../components/TickerSearch'

export function HomePage() {
  return (
    <section className="home">
      <h1 className="home__title">Read what a company told the SEC, one section at a time.</h1>
      <p className="home__lede">
        Footnote pulls a company’s annual (10-K) and quarterly (10-Q) reports from SEC EDGAR and
        splits them into the sections the form requires, such as Risk Factors and Management’s
        Discussion and Analysis.
      </p>
      <TickerSearch />
      <p className="home__examples">
        Or start with <Link to="/company/AAPL">AAPL</Link>, <Link to="/company/MSFT">MSFT</Link>{' '}
        or <Link to="/company/COST">COST</Link>.
      </p>
    </section>
  )
}
