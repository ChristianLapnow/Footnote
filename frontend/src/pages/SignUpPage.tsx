import { Link, useLocation } from 'react-router'
import { PASSWORD_HINT } from '../account'
import { signUp } from '../api'
import { AccountForm } from '../components/AccountForm'

/** Creating an account. The API checks the name and the password, and says what is wrong with them. */
export function SignUpPage() {
  const { state } = useLocation()
  return (
    <AccountForm
      title="Create an account"
      lede="An account keeps a list of companies you watch and the answers you get."
      button="Create account"
      waitingFor="Creating your account…"
      passwordKind="new-password"
      usernameHint="3 to 30 letters, digits, - or _, starting with a letter or a digit."
      passwordHint={PASSWORD_HINT}
      warning="Footnote does not ask for an email address, so a forgotten password cannot be reset. The account would be lost."
      send={signUp}
    >
      Have an account already?{' '}
      <Link to="/sign-in" state={state}>
        Sign in
      </Link>
      .
    </AccountForm>
  )
}
