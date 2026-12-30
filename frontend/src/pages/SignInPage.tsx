import { Link, useLocation } from 'react-router'
import { signIn } from '../api'
import { AccountForm } from '../components/AccountForm'

export function SignInPage() {
  const { state } = useLocation()
  return (
    <AccountForm
      title="Sign in"
      button="Sign in"
      waitingFor="Signing in…"
      passwordKind="current-password"
      send={signIn}
    >
      No account yet?{' '}
      <Link to="/sign-up" state={state}>
        Create an account
      </Link>
      . Reading, asking and comparing work without one.
    </AccountForm>
  )
}
