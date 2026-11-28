import { useEffect, useMemo, useState } from 'react'
import { CircleMarker, MapContainer, TileLayer, Tooltip, useMap } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'

type Station = {
  station_id: string
  name: string
  latitude: number | null
  longitude: number | null
  capacity: number | null
  bikes: number | null
  docks: number | null
  status: string
  last_update: string
  stale: boolean
  age_minutes: number
  risk_probability: number | null
}

type Replay = {
  ready: boolean
  issue_time: string | null
  stations: Station[]
  review_queue: Station[]
  model_queue: Station[]
  empty_stations: Station[]
  unavailable_count: number
  model_ready?: boolean
}

type Point = { at: string; bikes: number | null; docks: number | null }
type Evaluation = {
  status?: string
  policy_metrics?: Record<string, Record<string, unknown>>
  ranking_metrics?: Record<string, Record<string, unknown>>
  probability_metrics?: Record<string, Record<string, unknown>>
  protocol?: Record<string, unknown>
}

const barcelona: [number, number] = [41.3874, 2.1686]
const quarter = 15 * 60 * 1000
const fmtLocal = (value: string | Date | null, options: Intl.DateTimeFormatOptions = {}) =>
  value ? new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Madrid', ...options }).format(new Date(value)) : '—'
const floorQuarter = (value: Date) => new Date(Math.floor(value.getTime() / quarter) * quarter)

function MapResize({ view }: { view: string }) {
  const map = useMap()
  useEffect(() => { const timer = window.setTimeout(() => map.invalidateSize(), 120); return () => window.clearTimeout(timer) }, [map, view])
  return null
}

function TrendChart({ points, issueTime }: { points: Point[]; issueTime: string | null }) {
  const chart = useMemo(() => {
    const valid = points.filter((point) => point.bikes !== null)
    if (!valid.length) return null
    const values = valid.map((point) => point.bikes as number)
    const minTime = new Date(valid[0].at).getTime()
    const maxTime = new Date(valid[valid.length - 1].at).getTime()
    const maxBikes = Math.max(1, ...values)
    const minBikes = Math.min(0, ...values)
    const x = (time: number) => 48 + ((time - minTime) / Math.max(1, maxTime - minTime)) * 580
    const y = (bikes: number) => 12 + (1 - (bikes - minBikes) / Math.max(1, maxBikes - minBikes)) * 118
    return { minTime, maxTime, x, y, path: valid.map((point, index) => `${index ? 'L' : 'M'} ${x(new Date(point.at).getTime())} ${y(point.bikes as number)}`).join(' '), maxBikes }
  }, [points])
  if (!chart) return <div className="chart-empty">No inventory readings around this issue time.</div>
  const issueX = issueTime ? chart.x(new Date(issueTime).getTime()) : null
  const horizonX = issueTime ? chart.x(new Date(new Date(issueTime).getTime() + 60 * 60 * 1000).getTime()) : null
  return <div className="chart-wrap">
    <svg viewBox="0 0 650 160" role="img" aria-label="Bike inventory around forecast issue time">
      {issueX !== null && horizonX !== null && <rect x={issueX} y="9" width={Math.max(0, horizonX - issueX)} height="126" fill="#dff0e7" opacity=".72" />}
      {[0, 1, 2].map((line) => <line key={line} x1="48" x2="628" y1={12 + line * 59} y2={12 + line * 59} className="chart-grid" />)}
      <path d={chart.path} className="chart-line" />
      {issueX !== null && <line x1={issueX} x2={issueX} y1="8" y2="138" className="chart-issue" />}
      <text x="48" y="153" className="chart-label">{fmtLocal(new Date(chart.minTime), { hour: '2-digit', minute: '2-digit' })}</text>
      <text x="628" y="153" textAnchor="end" className="chart-label">{fmtLocal(new Date(chart.maxTime), { hour: '2-digit', minute: '2-digit' })}</text>
      <text x="56" y="25" className="chart-label">{chart.maxBikes} bikes</text>
      {issueX !== null && <text x={issueX + 5} y="26" className="chart-label">Issue</text>}
    </svg>
    <div className="chart-legend"><span><i className="legend-mark issue-mark" />Forecast issued</span><span><i className="legend-mark window-mark" />Next 60 minutes</span></div>
  </div>
}

function App() {
  const [tab, setTab] = useState<'replay' | 'results'>('replay')
  const [mobilePane, setMobilePane] = useState<'map' | 'queue'>('map')
  const [meta, setMeta] = useState<{
    data_ready: boolean
    first_snapshot?: string
    last_snapshot?: string
    scoring?: { scoring_runs?: number; runtime_seconds?: number; slot_fill_rate?: number } | null
  }>({ data_ready: false })
  const [at, setAt] = useState<Date | null>(null)
  const [replay, setReplay] = useState<Replay | null>(null)
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null)
  const [selected, setSelected] = useState<Station | null>(null)
  const [history, setHistory] = useState<Point[]>([])
  const [policy, setPolicy] = useState<'model' | 'rule'>('rule')
  const [playing, setPlaying] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([fetch('/api/meta').then((response) => response.json()), fetch('/api/evaluation').then((response) => response.json())])
      .then(([info, report]) => {
        setMeta(info)
        setEvaluation(report)
        if (info.data_ready && info.last_snapshot) setAt(floorQuarter(new Date(info.last_snapshot)))
      })
      .catch(() => setError('The DockWatch API is not available. Start the backend and refresh this page.'))
  }, [])

  useEffect(() => {
    if (!at) return
    fetch(`/api/replay?at=${encodeURIComponent(at.toISOString())}`)
      .then((response) => response.json())
      .then((data: Replay) => { setReplay(data); setError('') })
      .catch(() => setError('Could not load this replay step. Check that the API is running.'))
  }, [at])

  useEffect(() => {
    if (!selected || !at) { setHistory([]); return }
    fetch(`/api/history/${encodeURIComponent(selected.station_id)}?at=${encodeURIComponent(at.toISOString())}`)
      .then((response) => response.ok ? response.json() : { points: [] })
      .then((data) => setHistory(data.points ?? []))
      .catch(() => setHistory([]))
  }, [selected, at])

  useEffect(() => {
    if (!playing || !at || !meta.last_snapshot) return
    const timer = window.setInterval(() => {
      const next = new Date(at.getTime() + quarter)
      if (next > floorQuarter(new Date(meta.last_snapshot!))) setPlaying(false)
      else setAt(next)
    }, 850)
    return () => window.clearInterval(timer)
  }, [playing, at, meta.last_snapshot])

  const queue = policy === 'model' && replay?.model_ready ? replay.model_queue : replay?.review_queue ?? []
  const minAt = meta.first_snapshot ? floorQuarter(new Date(meta.first_snapshot)).getTime() : 0
  const maxAt = meta.last_snapshot ? floorQuarter(new Date(meta.last_snapshot)).getTime() : 0
  const current = at?.getTime() ?? maxAt
  const marked = selected ? replay?.stations.find((station) => station.station_id === selected.station_id) ?? selected : null

  const selectStation = (station: Station) => { setSelected(station); setMobilePane('queue') }
  const chooseAt = (value: number) => setAt(new Date(value))

  const formatPercent = (value: unknown) => typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '—'
  const metric = (name: string, key: string) => {
    const value = evaluation?.policy_metrics?.[name]?.[key]
    if (typeof value !== 'number') return '—'
    return key.includes('share') ? formatPercent(value) : value.toFixed(key.includes('minutes') || key.includes('run') ? 1 : 0)
  }

  return <div className="app-shell">
    <header className="topbar">
      <a className="brand" href="#" onClick={(event) => event.preventDefault()} aria-label="DockWatch home"><span className="brand-mark">D</span><span>dockwatch<span className="brand-period">.</span></span></a>
      <div className="topbar-right">
        <div className={`data-status ${meta.data_ready ? 'is-ready' : ''}`}><span className="status-dot" />{meta.data_ready ? 'Historical data loaded' : 'Waiting for historical data'}</div>
        <button className="profile-button" aria-label="Demo profile">M</button>
      </div>
    </header>

    <main>
      <section className="page-heading">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" />BARCELONA · BICING OPERATIONS</div>
          <h1>Keep every station<br className="mobile-break" /> moving.</h1>
          <p className="page-subtitle">A one-hour view of where bikes may run out.</p>
        </div>
        <div className="heading-actions">
          <button className={`tab-button ${tab === 'replay' ? 'active' : ''}`} onClick={() => setTab('replay')}>Live replay</button>
          <button className={`tab-button ${tab === 'results' ? 'active' : ''}`} onClick={() => setTab('results')}>Model results</button>
          <span className="divider" />
          <div className="timezone-label">LOCAL TIME <strong>CEST / CET</strong></div>
        </div>
      </section>

      {error && <div className="error-banner" role="alert">{error}</div>}

      {tab === 'replay' ? <>
        <section className="summary-row" aria-label="Replay summary">
          <div className="summary-card current-time"><span className="summary-icon clock-icon">◷</span><div><span className="summary-label">REPLAY ISSUE TIME</span><strong>{at ? fmtLocal(at, { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'No replay loaded'}</strong></div></div>
          <div className="summary-card"><span className="summary-icon stations-icon">⌖</span><div><span className="summary-label">STATIONS IN VIEW</span><strong>{replay?.stations.length ?? '—'} <small>stations</small></strong></div></div>
          <div className="summary-card"><span className="summary-icon empty-icon">!</span><div><span className="summary-label">ALREADY EMPTY</span><strong>{replay?.empty_stations.length ?? '—'} <small>stations</small></strong></div></div>
          <div className="summary-card"><span className="summary-icon unavailable-icon">⌁</span><div><span className="summary-label">DATA UNAVAILABLE</span><strong>{replay?.unavailable_count ?? '—'} <small>stations</small></strong></div></div>
        </section>

        <section className="workspace">
          <div className={`map-panel panel ${mobilePane === 'map' ? 'mobile-active' : ''}`}>
            <div className="panel-heading map-heading">
              <div><span className="panel-kicker">NETWORK OVERVIEW</span><h2>Station map</h2></div>
              <div className="map-legend"><span><i className="dot dot-risk" />High risk</span><span><i className="dot dot-empty" />Already empty</span><span><i className="dot dot-unavailable" />Unavailable</span></div>
            </div>
            <div className="map-frame">
              <MapContainer center={barcelona} zoom={13} scrollWheelZoom className="leaflet-map">
                <MapResize view={mobilePane} />
                <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                {(replay?.stations ?? []).filter((station) => station.latitude !== null && station.longitude !== null).map((station) => {
                  const empty = station.status === 'OPEN' && station.bikes === 0 && !station.stale
                  const risk = station.risk_probability ?? 0
                  const color = station.stale || station.status === 'UNKNOWN' ? '#8c9993' : empty ? '#dc795f' : risk >= 0.6 ? '#d46751' : risk >= 0.3 ? '#d6a455' : '#4a9f7b'
                  return <CircleMarker key={station.station_id} center={[station.latitude as number, station.longitude as number]} radius={marked?.station_id === station.station_id ? 9 : 6} pathOptions={{ color, fillColor: color, fillOpacity: .92, weight: marked?.station_id === station.station_id ? 3 : 1 }} eventHandlers={{ click: () => selectStation(station) }}>
                    <Tooltip direction="top" offset={[0, -7]}>{station.name} · {station.bikes === null ? '—' : `${station.bikes} bikes`}</Tooltip>
                  </CircleMarker>
                })}
              </MapContainer>
              {!replay?.ready && <div className="map-empty-overlay"><div className="map-empty-icon">⌖</div><strong>Your network will appear here</strong><span>Load the Bicing archive to begin a real historical replay.</span></div>}
              <div className="map-attribution-note">Barcelona, Spain <span>·</span> {replay?.stations.length ? `${replay.stations.length} stations reported` : 'Waiting for data'}</div>
              <div className="map-zoom-label">41.39° N<br />2.17° E</div>
            </div>
            <div className="map-footer"><span><i className="legend-mark issue-mark" />Scored at {at ? fmtLocal(at, { hour: '2-digit', minute: '2-digit' }) : '—'}</span><span>Forecast horizon <strong>+60 min</strong></span><button onClick={() => setMobilePane('queue')} className="mobile-switch">Open review queue <b>→</b></button></div>
          </div>

          <aside className={`queue-panel panel ${mobilePane === 'queue' ? 'mobile-active' : ''}`}>
            <div className="panel-heading queue-heading">
              <div><span className="panel-kicker">DISPATCHER REVIEW</span><h2>Five to check <span className="heading-count">{queue.length ? `0${queue.length}` : '—'}</span></h2></div>
              <span className="slot-badge">5 SLOTS</span>
            </div>
            <div className="queue-mode" aria-label="Queue policy">
              <button className={policy === 'model' ? 'selected' : ''} onClick={() => setPolicy('model')} disabled={!replay?.model_ready}>DockWatch model {!replay?.model_ready && <span className="soon-label">NOT TRAINED</span>}</button>
              <button className={policy === 'rule' ? 'selected' : ''} onClick={() => setPolicy('rule')}>Fewest bikes</button>
            </div>
            <div className="queue-list">
              {!replay?.ready ? <div className="queue-empty"><div className="empty-illustration">↗</div><strong>No replay data loaded</strong><p>Start with one month of 2024 station snapshots. The queue will rank real stations once ingestion completes.</p></div> : queue.length ? queue.map((station, index) => <button key={station.station_id} className={`station-row ${selected?.station_id === station.station_id ? 'active' : ''}`} onClick={() => setSelected(station)}>
                <span className="station-rank">0{index + 1}</span>
                <span className="station-main"><strong>{station.name}</strong><small>Station {station.station_id} <span>·</span> {station.bikes} bikes</small></span>
                <span className="station-risk">{policy === 'model' ? <><strong>{station.risk_probability === null ? '—' : `${Math.round(station.risk_probability * 100)}%`}</strong><small>risk</small></> : <><strong>{station.bikes}</strong><small>bikes</small></>}</span>
                <span className="row-chevron">›</span>
              </button>) : <div className="queue-empty"><strong>{policy === 'model' ? 'Model scores are not available' : 'No eligible stations'}</strong><p>{policy === 'model' ? 'Train and score the model to compare its queue with the fewest-bikes rule.' : 'No open, non-empty stations have a fresh reading at this issue time.'}</p></div>}
            </div>
            <div className="empty-section">
              <div className="empty-section-heading"><span><i className="dot dot-empty" />Already empty</span><strong>{replay?.empty_stations.length ?? '—'}</strong></div>
              {replay?.empty_stations.length ? <div className="empty-tags">{replay.empty_stations.slice(0, 4).map((station) => <button key={station.station_id} onClick={() => setSelected(station)}>{station.name}</button>)}</div> : <p className="empty-note">Empty stations appear here and stay out of the five review slots.</p>}
            </div>
            <div className="queue-footnote"><span className="live-dot" />{policy === 'model' && replay?.model_ready ? 'Ranked by next-hour stockout probability' : 'Sorted by lowest available bikes'}<button onClick={() => setMobilePane('map')} className="mobile-switch">View map <b>→</b></button></div>
          </aside>
        </section>

        <section className="replay-panel panel">
          <div className="replay-controls">
            <button className="play-button" onClick={() => setPlaying(!playing)} disabled={!meta.data_ready} aria-label={playing ? 'Pause replay' : 'Play replay'}>{playing ? 'Ⅱ' : '▶'}</button>
            <div className="replay-copy"><strong>Historical replay</strong><span>Step through each 15-minute forecast and reveal what followed.</span></div>
            <div className="replay-current"><span>ISSUE TIME</span><strong>{at ? fmtLocal(at, { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'}</strong></div>
          </div>
          <div className="slider-area">
            <div className="slider-ends"><span>{meta.first_snapshot ? fmtLocal(meta.first_snapshot, { day: '2-digit', month: 'short', year: 'numeric' }) : 'No data'}</span><span>{meta.last_snapshot ? fmtLocal(meta.last_snapshot, { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}</span></div>
            <input aria-label="Historical replay time" type="range" min={minAt} max={Math.max(minAt + 1, maxAt)} step={quarter} value={Math.min(current, Math.max(minAt, maxAt))} onChange={(event) => chooseAt(Number(event.target.value))} disabled={!meta.data_ready} />
            <div className="slider-ticks"><i /><i /><i /><i /><i /></div>
          </div>
          <div className="replay-end-note"><span>REPLAY MODE</span><strong>Same moment. Same five slots.</strong><small>Historical outcomes only; no prevented-stockout estimate.</small></div>
        </section>

        {marked && <section className="detail-panel panel">
          <div className="detail-heading"><div><span className="panel-kicker">STATION DETAIL</span><h2>{marked.name}</h2><span className="detail-id">STATION {marked.station_id}</span></div><button className="close-detail" onClick={() => setSelected(null)} aria-label="Close station details">×</button></div>
          <div className="detail-stats"><div><span>AVAILABLE BIKES</span><strong>{marked.bikes ?? '—'}</strong></div><div><span>AVAILABLE DOCKS</span><strong>{marked.docks ?? '—'}</strong></div><div><span>LAST UPDATE</span><strong>{fmtLocal(marked.last_update, { hour: '2-digit', minute: '2-digit' })}</strong></div><div><span>FORECAST ISSUE</span><strong>{at ? fmtLocal(at, { hour: '2-digit', minute: '2-digit' }) : '—'}</strong></div></div>
          <TrendChart points={history} issueTime={at?.toISOString() ?? null} />
        </section>}
      </> : <section className="results-panel panel">
        <div className="results-title"><div><span className="panel-kicker">HELD-OUT COMPARISON</span><h2>Did the model warn earlier?</h2><p>Same five review slots, the same 60-minute cooldown, evaluated on November and December 2024.</p></div><span className={`results-state ${evaluation?.status === 'measured' ? 'measured' : ''}`}>{evaluation?.status === 'measured' ? 'MEASURED' : 'AWAITING DATA'}</span></div>
        {evaluation?.policy_metrics ? <>
          <div className="results-table-wrap"><table><thead><tr><th>Policy</th><th>Episodes warned</th><th>Median lead</th><th>False alerts / run</th><th>Rush hour</th><th>Weekends</th><th>Low capacity</th></tr></thead><tbody>
            {(['lightgbm', 'logistic', 'fewest_bikes'] as const).map((name) => <tr key={name}><th>{name === 'fewest_bikes' ? 'Fewest bikes' : name === 'lightgbm' ? 'DockWatch · LightGBM' : 'Logistic regression'}</th><td>{metric(name, 'share_warnable_episodes_warned')}</td><td>{metric(name, 'median_warning_lead_minutes_interval_midpoint')} min</td><td>{metric(name, 'false_alerts_per_run')}</td><td>{formatPercent(evaluation.policy_metrics?.[name]?.subgroups && (evaluation.policy_metrics[name].subgroups as Record<string, Record<string, unknown>>).rush_hour?.share_warned)}</td><td>{formatPercent(evaluation.policy_metrics?.[name]?.subgroups && (evaluation.policy_metrics[name].subgroups as Record<string, Record<string, unknown>>).weekend?.share_warned)}</td><td>{formatPercent(evaluation.policy_metrics?.[name]?.subgroups && (evaluation.policy_metrics[name].subgroups as Record<string, Record<string, unknown>>).low_capacity_quartile?.share_warned)}</td></tr>)}
          </tbody></table></div>
          <div className="probability-cards">{(['lightgbm', 'logistic', 'fewest_bikes'] as const).map((name) => {
            const ranking = evaluation.ranking_metrics?.[name]
            const probability = evaluation.probability_metrics?.[name]
            return <div className="prob-card" key={name}><span>{name === 'lightgbm' ? 'LIGHTGBM' : name === 'logistic' ? 'LOGISTIC REGRESSION' : 'FEWEST-BIKES RANKING'}</span><strong>AP {typeof ranking?.average_precision === 'number' ? ranking.average_precision.toFixed(3) : '—'}</strong><small>{probability ? `Brier score ${typeof probability.brier_score === 'number' ? probability.brier_score.toFixed(3) : '—'} · ` : 'No probability forecast · '}{`prevalence ${formatPercent(ranking?.positive_prevalence)}`}</small></div>
          })}</div>
        </> : <div className="results-empty"><div className="results-chart-icon"><span /><span /><span /><span /><span /></div><strong>No measured results yet</strong><p>The holdout report is written after data preparation, model training, and evaluation finish. This page will read the saved output directly.</p><div className="results-empty-note">No demo metrics are shown before a real holdout run.</div></div>}
        <div className="results-caveat"><span>READ THE RESULT CAREFULLY</span><p>Replay measures historical stockouts that received a timely warning. It cannot tell us how many stockouts a dispatcher would have prevented; that needs an operational pilot.</p></div>
      </section>}

      <footer className="page-footer"><span>DOCKWATCH <i>·</i> HISTORICAL DECISION SUPPORT</span><span>{meta.scoring ? `${meta.scoring.scoring_runs ?? 0} scoring runs · ${meta.scoring.runtime_seconds ?? '—'}s · ${formatPercent(meta.scoring.slot_fill_rate)} slot fill` : 'Scoring has not run'} <i>·</i> Europe/Madrid</span></footer>
    </main>
  </div>
}

export default App
