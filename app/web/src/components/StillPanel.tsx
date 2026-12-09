import { callStillUrl } from '../api'
import type { Call } from '../types'

/** The court-overlay still for one call. */
export default function StillPanel({ call }: { call: Call }) {
  return (
    <div className="still-panel">
      <img src={callStillUrl(call.run_id, call.event)} alt={`still of call ${call.event}`} />
    </div>
  )
}
