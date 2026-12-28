import { useState, useEffect } from 'react'
import { api } from '../../../lib/api'
import { Button, Modal, Note, Caption, TextArea } from '../../../components/admin/ui'

// "Unsubscribe these contacts": the committee at a club asked not to be emailed, so every contact in this
// segment TODAY is opted out, one by one, as if each had clicked the unsubscribe link. It is not a block on
// the club: someone added to the club later is a new person and is emailed as usual. The server counts first
// and only applies the count the person was shown, so a segment that changed in between opts out nobody.
const DEFAULT_REASON = 'The committee asked not to be emailed by BetterCricket'

export default function OptOutContactsButton({ segment, total }) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState(DEFAULT_REASON)
  const [preview, setPreview] = useState(null)
  const [done, setDone] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return undefined
    let live = true
    setPreview(null); setDone(null); setError('')
    api.commsSegmentOptOut(segment.id, { reason: DEFAULT_REASON })
      .then(r => { if (live) setPreview(r) })
      .catch(e => { if (live) setError(e.message) })
    return () => { live = false }
  }, [open, segment.id])

  const apply = async () => {
    setBusy(true); setError('')
    try {
      setDone(await api.commsSegmentOptOut(segment.id, { reason, apply: true, expected_count: preview.contacts }))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const close = () => setOpen(false)
  const reasonOk = reason.trim().length >= 3

  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)} disabled={!total}
        title="Opt out everyone in this segment, for example when a committee asks not to be emailed">Unsubscribe these…</Button>
      {open && (
        <Modal onClose={close} title="Unsubscribe the contacts in this segment?" width={520}
          subtitle="Everyone in the saved version of this segment today is opted out of all BetterCricket emails and campaigns."
          footer={done ? <Button variant="primary" onClick={close}>Close</Button> : <>
            <Button onClick={close}>Cancel</Button>
            <Button variant="danger" disabled={busy || !preview || preview.contacts === 0 || !reasonOk} onClick={apply}>
              {busy ? 'Unsubscribing…' : `Unsubscribe ${preview ? preview.contacts : ''} contact${preview?.contacts === 1 ? '' : 's'}`}
            </Button>
          </>}>
          <div className="space-y-3 text-[13px] text-pb-dim" data-testid="optout-modal">
            {error && <Note toneKey="block">{error}</Note>}
            {!preview && !error && <p>Counting…</p>}
            {preview && !done && (
              <>
                <p data-testid="optout-count">
                  <b className="text-pb-text">{preview.contacts}</b> contact{preview.contacts === 1 ? '' : 's'}
                  {preview.clubs > 0 && <> at <b className="text-pb-text">{preview.clubs}</b> club{preview.clubs === 1 ? '' : 's'}</>}
                  {preview.no_club > 0 && <> ({preview.no_club} not linked to a club)</>} would be unsubscribed.
                  {preview.contacts === 0 && ' Nobody in this segment can be emailed today, so there is nothing to do.'}
                </p>
                {preview.sample.length > 0 && (
                  <ul className="list-disc pl-5 space-y-0.5">
                    {preview.sample.map(x => (
                      <li key={x.email}>{x.name ? `${x.name}, ` : ''}{x.email}{x.club ? ` (${x.club})` : ''}</li>
                    ))}
                    {preview.contacts > preview.sample.length && <li>and {preview.contacts - preview.sample.length} more</li>}
                  </ul>
                )}
                <div>
                  <Caption>Why (kept on each contact and in the activity log)</Caption>
                  <TextArea value={reason} rows={2} maxLength={300} onChange={e => setReason(e.target.value)} aria-label="Reason for unsubscribing" />
                </div>
                <p>
                  This only covers the people in the segment now. Anyone added to these clubs later is a new contact and is emailed as
                  usual. You can put one person back from their own record by turning Subscribed on.
                </p>
              </>
            )}
            {done && (
              <p data-testid="optout-done">
                Done. <b className="text-pb-text">{done.contacts}</b> contact{done.contacts === 1 ? ' is' : 's are'} unsubscribed
                {done.clubs > 0 && <> at {done.clubs} club{done.clubs === 1 ? '' : 's'}</>}. Campaigns and emails skip them from now on, and the
                Directory record of each person is marked so a refresh cannot bring them back.
              </p>
            )}
          </div>
        </Modal>
      )}
    </>
  )
}
