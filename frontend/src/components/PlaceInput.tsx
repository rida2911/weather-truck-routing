import { useEffect, useId, useState } from 'react'
import { geocode } from '../api'
import type { Place } from '../types'

interface Props {
  label: string
  value: Place | null
  onChange: (p: Place | null) => void
  placeholder: string
}

/** Text input with debounced place search and keyboard navigation. */
export default function PlaceInput({ label, value, onChange, placeholder }: Props) {
  const [text, setText] = useState(value?.label ?? '')
  const [results, setResults] = useState<Place[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const listId = useId()

  // Keep the text in sync when the value is set from outside (example trip, swap).
  const [prevValue, setPrevValue] = useState(value)
  if (value !== prevValue) {
    setPrevValue(value)
    if (value) setText(value.label)
  }

  // Search only while the text is not the label of the chosen place.
  const q = text.trim()
  const searching = q.length >= 3 && !(value && value.label === text)
  useEffect(() => {
    if (!searching) return
    const ctrl = new AbortController()
    const timer = window.setTimeout(async () => {
      setLoading(true)
      try {
        const r = await geocode(q, ctrl.signal)
        setResults(r)
        setActive(0)
        setOpen(true)
        setError(r.length ? null : 'No places found')
      } catch (e) {
        if (!ctrl.signal.aborted) setError((e as Error).message)
      } finally {
        if (!ctrl.signal.aborted) setLoading(false)
      }
    }, 300)
    return () => {
      ctrl.abort()
      window.clearTimeout(timer)
      setLoading(false)
    }
  }, [q, searching])

  const choose = (p: Place) => {
    setText(p.label)
    onChange(p)
    setOpen(false)
    setResults([])
    setError(null)
  }

  return (
    <label className="field place">
      <span>{label}</span>
      <div className="place-wrap">
        <input
          value={text}
          placeholder={placeholder}
          role="combobox"
          aria-expanded={open && searching && results.length > 0}
          aria-controls={listId}
          autoComplete="off"
          onChange={(e) => {
            setText(e.target.value)
            if (value) onChange(null)
          }}
          onFocus={() => results.length && setOpen(true)}
          onBlur={() => window.setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (!open || !results.length) return
            if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => (a + 1) % results.length) }
            else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => (a - 1 + results.length) % results.length) }
            else if (e.key === 'Enter') { e.preventDefault(); choose(results[active]) }
            else if (e.key === 'Escape') setOpen(false)
          }}
        />
        {loading && <span className="spinner small" aria-hidden />}
        {value && !loading && <span className="tick" aria-label="Place selected">✓</span>}
        {open && searching && results.length > 0 && (
          <ul className="suggestions" id={listId} role="listbox">
            {results.map((r, i) => (
              <li
                key={`${r.label}-${i}`}
                role="option"
                aria-selected={i === active}
                className={i === active ? 'active' : ''}
                onMouseDown={(e) => { e.preventDefault(); choose(r) }}
                onMouseEnter={() => setActive(i)}
              >
                {r.label}
              </li>
            ))}
          </ul>
        )}
      </div>
      {error && !value && <small className="hint error-text">{error}</small>}
    </label>
  )
}
