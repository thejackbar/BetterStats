import { useState } from 'react'
import { Link } from 'react-router-dom'

// The amber "N players have no mobile" note on the three last-4 PIN screens (Player Dashboard,
// BetterSelect self-service link, net check-in). `missing` is the server's phone_coverage.missing:
// each active player with no usable mobile. "See who" opens the list; each name opens that player's
// profile on the Players page so the admin can add the number there.
export default function MissingPhonesNote({ count, missing = [], children }) {
  const [open, setOpen] = useState(false)
  const list = Array.isArray(missing) ? missing : []
  return (
    <div className="mt-2 text-[12.5px] rounded-lg px-3 py-2" data-missing-phones
      style={{ background: 'color-mix(in srgb, var(--pb-amber) 12%, transparent)', color: 'var(--pb-amber)' }}>
      <div>
        {children}
        {list.length > 0 && (
          <>
            {' '}
            <button type="button" className="underline font-semibold" aria-expanded={open}
              data-missing-phones-toggle onClick={() => setOpen((o) => !o)}>
              {open ? 'Hide the list' : `See who (${count ?? list.length})`}
            </button>
          </>
        )}
      </div>
      {open && list.length > 0 && (
        <>
          <ul className="mt-2 flex flex-wrap gap-1.5 max-h-56 overflow-y-auto" data-missing-phones-list>
            {list.map((p) => (
              <li key={p.id} className="min-w-0">
                <Link to={`/admin/players?edit=${encodeURIComponent(p.id)}`}
                  className="inline-block max-w-full truncate rounded-full px-2.5 py-0.5 text-pb-text hover:underline"
                  style={{ background: 'color-mix(in srgb, var(--pb-amber) 18%, transparent)' }}>
                  {p.name}
                </Link>
              </li>
            ))}
          </ul>
          <div className="mt-1.5 text-[11.5px] text-pb-faint">Tap a name to open their profile and add a mobile.</div>
        </>
      )}
    </div>
  )
}
