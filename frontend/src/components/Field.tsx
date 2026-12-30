import { useId } from 'react'
import type { ComponentProps } from 'react'

/** A text box with its label and, where there is one, what is asked of it. */
export function Field({
  label,
  hint,
  ...input
}: { label: string; hint?: string } & ComponentProps<'input'>) {
  const id = useId()
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        {label}
      </label>
      {hint && (
        <p className="field__hint" id={`${id}-hint`}>
          {hint}
        </p>
      )}
      {/* No capitals and no spelling help: both change or mark what was typed, and some
          browsers send the text of a shown password away to have its spelling checked. */}
      <input
        id={id}
        className="field__input"
        aria-describedby={hint ? `${id}-hint` : undefined}
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
        required
        {...input}
      />
    </div>
  )
}

/** The box to tick to read what was typed in the password boxes of a form. */
export function ShowPassword({
  shown,
  onChange,
}: {
  shown: boolean
  onChange: (shown: boolean) => void
}) {
  return (
    <label className="show-password">
      <input
        type="checkbox"
        checked={shown}
        onChange={(event) => onChange(event.target.checked)}
      />{' '}
      Show password
    </label>
  )
}
