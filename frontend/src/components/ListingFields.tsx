import { useState } from 'react'
import { generateListing, type Inventory, type Listing } from '../api/inventory'

interface FieldsProps {
  item?: Listing
  categories: Inventory['categories']
  saving: boolean
  generating: boolean
  setGenerating: (busy: boolean) => void
  markDirty: () => void
}

interface SpecRow {
  name: string
  value: string
  json: boolean
}

const specKey = (name: string) => name.trim().toLowerCase().replace(/[_ -]+/g, ' ')

// Keep the user's spelling and order when adding generated or manually entered tags.
function mergeTags(current: string[], additions: string[]) {
  const result = [...current]
  for (const tag of additions) {
    const value = tag.trim()
    if (value && !result.some(existing => existing.toLowerCase() === value.toLowerCase())) {
      result.push(value)
    }
  }
  return result
}

/** Only these descriptive fields may be changed by the optional assistant. */
export function ListingFields({ item, categories, saving, generating, setGenerating, markDirty }: FieldsProps) {
  const [name, setName] = useState(item?.name ?? '')
  const [category, setCategory] = useState(String(item?.category ?? ''))
  const [description, setDescription] = useState(item?.description ?? '')
  const [tags, setTags] = useState<string[]>(item?.tags ?? [])
  const [draft, setDraft] = useState('')
  const [rows, setRows] = useState<SpecRow[]>(() =>
    Object.entries(item?.specifications ?? {}).map(([name, value]) => ({
      name, value: typeof value === 'string' ? value : JSON.stringify(value), json: typeof value !== 'string',
    })))
  const [information, setInformation] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  function addTag() {
    if (!draft.trim() || tags.length >= 8) return
    setTags(mergeTags(tags, [draft]))
    setDraft('')
    markDirty()
  }

  async function generate() {
    if (generating || saving || !information.trim()) return
    setGenerating(true)
    setNotice('')
    setError('')
    try {
      const suggestion = await generateListing(information.trim())
      const match = categories.find(c => c.name === suggestion.category)
      const specs = Object.entries(suggestion.specifications)
      if (!suggestion.name && !suggestion.description && !match && !specs.length && !suggestion.tags.length) {
        setNotice('No listing details could be extracted. Please provide more product information.')
        return
      }

      // Work on a copy so declining the prompt leaves every field untouched.
      const conflicts: string[] = []
      if (name.trim() && suggestion.name && name !== suggestion.name) conflicts.push('product name')
      if (description.trim() && suggestion.description && description !== suggestion.description) conflicts.push('description')
      if (category && match && category !== String(match.id)) conflicts.push('category')
      const merged = [...rows]
      for (const [key, value] of specs) {
        const index = merged.findIndex(row => specKey(row.name) === specKey(key))
        if (index === -1) merged.push({ name: key, value, json: false })
        else if (merged[index].value !== value) {
          if (merged[index].value.trim()) conflicts.push(merged[index].name)
          merged[index] = { ...merged[index], value, json: false }
        }
      }
      if (conflicts.length && !window.confirm('Replace existing values for ' + conflicts.join(', ') + '?')) {
        setNotice('Your existing details were kept.')
        return
      }

      if (suggestion.name) setName(suggestion.name)
      if (suggestion.description) setDescription(suggestion.description)
      if (match) setCategory(String(match.id))
      if (specs.length) setRows(merged)
      // Manual tags, including an uncommitted entry, have priority over suggestions.
      const combined = mergeTags(tags, [draft, ...suggestion.tags])
      if (suggestion.tags.length) {
        setTags(combined.slice(0, 8))
        setDraft('')
      }
      markDirty()
      setNotice('Listing details generated. Review and edit them before saving.' +
        (combined.length > 8 ? ' Only the first 8 tags were included.' : ''))
    } catch (reason) {
      setError(reason instanceof Error && !(reason instanceof TypeError)
        ? reason.message : 'Couldn’t reach the assistant. Retry or enter your product details manually.')
    } finally {
      setGenerating(false)
    }
  }

  return <div className="inv-stack">
    {!item && <section className="inv-box inv-assistant">
      <h2>AI Listing Assistant</h2>
      <p>Describe your product in a few words, and AI will generate a title, description, category, specifications and tags for you.</p>
      {/* No name attribute: these temporary notes never enter the product submission. */}
      <textarea aria-label="Product information for AI" rows={3} maxLength={4000} value={information}
        placeholder="e.g. Yamaha F310 acoustic guitar, six strings, spruce top, natural finish, suitable for beginners."
        disabled={generating || saving} onChange={e => setInformation(e.target.value)} />
      <button className="inv-primary" type="button" onClick={generate}
        disabled={generating || saving || !information.trim()}>{generating ? 'Generating...' : 'Generate Listing'}</button>
      {error && <p role="alert">{error}</p>}
      {notice ? <p role="status">{notice}</p> : <p>Review and edit generated details before saving.</p>}
    </section>}

    {/* Prevent changes to the merge target while a suggestion is in flight. */}
    <fieldset disabled={generating} className="inv-stack inv-fields">
      <section className="inv-box">
        <h2>Product information</h2>
        <label>Product name<input name="name" value={name} onChange={e => setName(e.target.value)} required maxLength={200} /></label>
        <label>Category<select name="category" value={category} onChange={e => setCategory(e.target.value)} required>
          <option value="" disabled>Select a category</option>
          {categories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select></label>
        <label>Description<textarea name="description" rows={5} value={description} onChange={e => setDescription(e.target.value)} required /></label>
        <label htmlFor="tag-entry">Tags ({tags.length}/8)</label>
        <div className="inv-tag-entry">
          <input id="tag-entry" value={draft} placeholder="Enter a tag" disabled={tags.length >= 8}
            onChange={e => setDraft(e.target.value)} onKeyDown={e => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); addTag() }
            }} />
          <button type="button" disabled={!draft.trim() || tags.length >= 8} onClick={addTag}>Add tag</button>
        </div>
        {tags.length > 0 && <div className="inv-tags">{tags.map(tag =>
          <button key={tag} type="button" aria-label={'Remove tag ' + tag} onClick={() => {
            setTags(tags.filter(value => value !== tag))
            markDirty()
          }}>{tag} ×</button>)}</div>}
        <input type="hidden" name="tags" value={JSON.stringify(mergeTags(tags, [draft]))} />
      </section>
      <SpecificationFields rows={rows} setRows={setRows} markDirty={markDirty} />
    </fieldset>
  </div>
}

/** Controlled rows let the assistant merge text without losing hand-edited JSON. */
function SpecificationFields({ rows, setRows, markDirty }: {
  rows: SpecRow[]; setRows: (rows: SpecRow[]) => void; markDirty: () => void
}) {
  function update(index: number, changes: Partial<SpecRow>) {
    setRows(rows.map((row, i) => i === index ? { ...row, ...changes } : row))
  }

  return <section className="inv-box">
    <h2>Specifications</h2>
    <p>Use text for labels or JSON for numbers, lists and grouped properties.</p>
    {rows.map((row, i) => <div className="inv-spec" key={i}>
      <input name="specKey" aria-label="Specification name" placeholder="e.g. Material" value={row.name}
        onChange={e => update(i, { name: e.target.value })} required />
      <input name="specValue" aria-label="Specification value" placeholder="e.g. Maple" value={row.value}
        onChange={e => update(i, { value: e.target.value })} />
      <select name="specFormat" aria-label="Value format" value={row.json ? 'json' : 'text'}
        onChange={e => update(i, { json: e.target.value === 'json' })}>
        <option value="text">Text</option><option value="json">JSON</option>
      </select>
      <button type="button" aria-label="Remove specification" onClick={() => {
        setRows(rows.filter((_, index) => index !== i))
        markDirty()
      }}>×</button>
    </div>)}
    <button type="button" onClick={() => {
      setRows([...rows, { name: '', value: '', json: false }])
      markDirty()
    }}>+ Add specification</button>
  </section>
}
