import { useEffect, useRef } from 'react'
import { getCategories } from '../api/catalogue'
import { useRequest } from '../api/useRequest'
import { Icon } from './Icon'

// These are visual hints only. API records determine the labels, IDs and order.
function categoryIcon(name: string) {
  if (/string/i.test(name)) return 'guitar'
  if (/percussion/i.test(name)) return 'drum'
  if (/keyboard/i.test(name)) return 'keys'
  if (/wind/i.test(name)) return 'wind'
  return 'music'
}

interface CategoryNavProps {
  selected: number | null
  onSelect: (id: number | null) => void
}

/** The menu fetch is independent of the changing grid query. */
export function CategoryNav({ selected, onSelect }: CategoryNavProps) {
  const { state, retry } = useRequest(getCategories)
  const menu = useRef<HTMLDivElement>(null)

  useEffect(() => {
    // A bookmarked category may initially be outside the mobile scroll area.
    menu.current?.querySelector('[aria-pressed="true"]')?.scrollIntoView({
      inline: 'nearest', block: 'nearest',
    })
  }, [selected, state.status])

  return (
    <nav aria-label="Instrument categories" className="category-nav">
      <div className="container categories" ref={menu}>
        <button aria-pressed={selected === null} onClick={() => onSelect(null)}>
          <Icon name="grid" /> All Instruments
        </button>
        {state.status === 'loading' && <span role="status">Loading categories…</span>}
        {state.status === 'error' && (
          <span role="alert">Categories unavailable. <button onClick={retry}>Retry</button></span>
        )}
        {state.status === 'success' && state.data.map(category => (
          <button key={category.id} aria-pressed={category.id === selected}
            onClick={() => onSelect(category.id)}>
            <Icon name={categoryIcon(category.name)} /> {category.name}
          </button>
        ))}
      </div>
    </nav>
  )
}
