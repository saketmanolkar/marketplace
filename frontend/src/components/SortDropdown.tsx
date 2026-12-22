import { sortLabels, type Filters } from '../types/catalogue'
import { Icon } from './Icon'

interface SortProps {
  sort: Filters['sort']
  onChange: (sort: Filters['sort']) => void
}

/** Native select keeps keyboard and touch navigation platform-specific. */
export function SortDropdown({ sort, onChange }: SortProps) {
  return (
    <label className="sort">
      <span>Sort by</span>
      <select value={sort} onChange={event => onChange(event.target.value as Filters['sort'])}>
        {Object.entries(sortLabels).map(([value, label]) => (
          <option key={value} value={value}>{label}</option>
        ))}
      </select>
      <Icon name="down" />
    </label>
  )
}
