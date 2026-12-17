/** Formatting helpers. Times are unix seconds; zone-aware via the checkpoint's UTC offset. */

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "CST"/"CDT" from an IANA zone when the browser knows it; else the API's label (e.g. "GMT-6"). */
function zoneLabel(ts: number, fallback: string, tzName?: string): string {
  if (!tzName) return fallback
  try {
    const parts = new Intl.DateTimeFormat('en-US', { timeZone: tzName, timeZoneName: 'short' }).formatToParts(new Date(ts * 1000))
    return parts.find((p) => p.type === 'timeZoneName')?.value ?? fallback
  } catch {
    return fallback
  }
}

/** withDay: true -> "Thu Dec 17, 1:00 PM CST"; false -> "Thu 1:00 PM CST" */
export function formatAt(ts: number, offsetS: number, tzAbbr: string, withDay = true, tzName?: string): string {
  const tz = zoneLabel(ts, tzAbbr, tzName)
  const d = new Date((ts + offsetS) * 1000)
  const h = d.getUTCHours()
  const m = d.getUTCMinutes().toString().padStart(2, '0')
  const time = `${h % 12 || 12}:${m} ${h < 12 ? 'AM' : 'PM'}`
  const day = `${DAYS[d.getUTCDay()]} ${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`
  return withDay ? `${day}, ${time} ${tz}` : `${DAYS[d.getUTCDay()]} ${time} ${tz}`
}

export function formatDuration(seconds: number): string {
  const total = Math.round(seconds / 60)
  const h = Math.floor(total / 60)
  const m = total % 60
  if (h >= 24) {
    const d = Math.floor(h / 24)
    return `${d}d ${h % 24}h ${m.toString().padStart(2, '0')}m`
  }
  return `${h}h ${m.toString().padStart(2, '0')}m`
}

export const miles = (v: number) => `${Math.round(v).toLocaleString()} mi`

export function localInputValue(d: Date): string {
  const pad = (n: number) => n.toString().padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function nextHour(): Date {
  const d = new Date()
  d.setMinutes(0, 0, 0)
  d.setHours(d.getHours() + 1)
  return d
}
