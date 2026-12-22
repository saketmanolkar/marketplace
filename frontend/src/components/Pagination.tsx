import type { ProductPage } from '../types/catalogue'

interface PaginationProps {
  data: ProductPage
  page: number
  onPage: (page: number) => void
}

/** DRF's links control navigation. Its default page size only determines the number labels. */
export function Pagination({ data, page, onPage }: PaginationProps) {
  if (!data.previous && !data.next) return null
  const total = Math.ceil(data.count / 12)
  const first = Math.max(1, Math.min(page - 1, total - 2))
  const pages = Array.from({ length: Math.min(3, total) }, (_, index) => first + index)

  return (
    <nav className="pagination" aria-label="Product pages">
      <button disabled={!data.previous} onClick={() => onPage(page - 1)}>Previous</button>
      {pages.map(number => (
        <button key={number} aria-label={`Page ${number} of ${total}`}
          aria-current={number === page ? 'page' : undefined}
          onClick={() => onPage(number)}>{number}</button>
      ))}
      <button disabled={!data.next} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  )
}
