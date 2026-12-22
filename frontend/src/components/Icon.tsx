// Small inline line icons keep controls legible without an icon library.
const paths = {
  cart: 'M2 3h3l3 13h11l3-9H6M10 20a1 1 0 1 1-2 0 1 1 0 0 1 2 0M20 20a1 1 0 1 1-2 0 1 1 0 0 1 2 0',
  search: 'M20.5 20.5 16 16 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
  clear: 'M6 6l12 12M18 6 6 18',
  down: 'm6 9 6 6 6-6',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  guitar: 'M12 9 18 3l3 3-6 6c1 2 0 4-2.5 4.5C11 24 1 21 3 14c.6-1.7 2.1-2.6 4-2.9C7.8 8.5 10 8 12 9ZM12 12l5-5M11 14a1.4 1.4 0 1 1-2.8 0 1.4 1.4 0 1 1 2.8 0M5.8 16l2.2 2.2',
  drum: 'M3 10a9 3 0 1 0 18 0 9 3 0 1 0-18 0M3 10v7a9 3 0 0 0 18 0v-7M5 12l3 7 4-6 4 6 3-7M5 2l5 7M19 2l-5 7',
  keys: 'M2 6a1 1 0 0 1 1-1h18a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1zM7 5v14m5-14v14m5-14v14M6 5v7h2V5m8 0v7h2V5',
  wind: 'M3 10h12l6-4v12l-6-4H3m12-4v4M6 10V7m4 3V7M5 7h2m2 0h2M5 14v1a3 3 0 0 0 3 3h3a3 3 0 0 0 3-3v-1',
  music: 'M9 17V5l12-2v12M9 9l12-2M9 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0m12-2a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  tag: 'M3 4v7l10 10 8-8L11 3H4zM8 8h.1',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  back: 'M20 12H4m6-6-6 6 6 6',
  chevron: 'm9 6 6 6-6 6',
  image: 'M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M16 8h.1',
}

export function Icon({ name }: { name: keyof typeof paths }) {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  )
}
