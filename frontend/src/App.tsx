import { BrowserRouter, Route, Routes } from 'react-router'
import { Layout } from './components/Layout'
import { AccountPage } from './pages/AccountPage'
import { CompanyPage } from './pages/CompanyPage'
import { CompareCompaniesPage } from './pages/CompareCompaniesPage'
import { ComparePage } from './pages/ComparePage'
import { FilingPage } from './pages/FilingPage'
import { HistoryPage } from './pages/HistoryPage'
import { HomePage } from './pages/HomePage'
import { NotFoundPage } from './pages/NotFoundPage'
import { SavedAnswerPage } from './pages/SavedAnswerPage'
import { SignInPage } from './pages/SignInPage'
import { SignUpPage } from './pages/SignUpPage'

/** The route table: which page component is shown for which URL. */
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/company/:ticker" element={<CompanyPage />} />
        <Route path="/company/:ticker/compare" element={<ComparePage />} />
        <Route path="/company/:ticker/compare-companies" element={<CompareCompaniesPage />} />
        <Route path="/filings/:id" element={<FilingPage />} />
        <Route path="/sign-in" element={<SignInPage />} />
        <Route path="/sign-up" element={<SignUpPage />} />
        <Route path="/account" element={<AccountPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/history/:id" element={<SavedAnswerPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  )
}
