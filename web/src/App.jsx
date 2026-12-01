import { useCallback, useEffect, useState } from 'react'
import './App.css'

const API_URL = import.meta.env.VITE_API_URL || ''

async function getJson(path) {
  const response = await fetch(`${API_URL}${path}`)
  if (!response.ok) throw new Error(`API request failed (${response.status})`)
  return response.json()
}

function formatTime(value) {
  if (!value) return 'No data yet'
  return new Date(value).toLocaleString()
}

function Metric({ label, value, unit, icon }) {
  return (
    <article className="metric-card">
      <div className="metric-icon" aria-hidden="true">{icon}</div>
      <div className="metric-label">{label}</div>
      <div className="metric-value">{value ?? '—'} <span>{unit}</span></div>
    </article>
  )
}

function TrendChart({ records }) {
  const points = [...records].reverse()
  const values = points.map((record) => record.temperature_c)
  const min = Math.min(...values, 0)
  const max = Math.max(...values, 1)
  const range = max - min || 1
  const coordinates = values.map((value, index) => {
    const x = values.length < 2 ? 0 : (index / (values.length - 1)) * 100
    const y = 90 - ((value - min) / range) * 78
    return `${x},${y}`
  }).join(' ')

  return (
    <div className="chart-wrap">
      {values.length > 1 ? (
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="Recent temperature trend">
          <line x1="0" y1="90" x2="100" y2="90" className="chart-axis" />
          <polyline points={coordinates} className="chart-line" />
        </svg>
      ) : <div className="chart-empty">Waiting for more verified readings</div>}
      <div className="chart-caption"><span>OLDER</span><span>TEMPERATURE · °C</span><span>NOW</span></div>
    </div>
  )
}

function App() {
  const [data, setData] = useState({
    summary: {},
    devices: [],
    telemetry: [],
    alerts: [],
    audit: [],
    refreshedAt: null,
  })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [clock, setClock] = useState(0)
  const [showProvision, setShowProvision] = useState(false)
  const [provisionedToken, setProvisionedToken] = useState('')
  const [provisionError, setProvisionError] = useState('')
  const [provisioning, setProvisioning] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [summary, devices, telemetry, alerts, audit] = await Promise.all([
        getJson('/api/summary'),
        getJson('/api/devices'),
        getJson('/api/telemetry?limit=30'),
        getJson('/api/alerts?limit=10'),
        getJson('/api/audit?limit=10'),
      ])
      setData({ summary, devices, telemetry, alerts, audit, refreshedAt: Date.now() })
      setError('')
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const initialLoad = window.setTimeout(refresh, 0)
    const refreshTimer = window.setInterval(refresh, 5000)
    const clockTimer = window.setInterval(() => setClock(Date.now()), 1000)
    return () => {
      window.clearTimeout(initialLoad)
      window.clearInterval(refreshTimer)
      window.clearInterval(clockTimer)
    }
  }, [refresh])

  async function provisionDevice(event) {
    event.preventDefault()
    const form = event.currentTarget
    const formData = new FormData(form)
    setProvisioning(true)
    setProvisionError('')
    setProvisionedToken('')
    try {
      const response = await fetch(`${API_URL}/api/devices`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Admin-Key': formData.get('adminKey'),
        },
        body: JSON.stringify({
          device_id: formData.get('deviceId'),
          name: formData.get('deviceName'),
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Device provisioning failed')
      setProvisionedToken(result.device_token)
      form.reset()
      refresh()
    } catch (requestError) {
      setProvisionError(requestError.message)
    } finally {
      setProvisioning(false)
    }
  }

  const latest = data.summary.latest
  const latestAnomaly = data.alerts[0]

  return (
    <main className="dashboard">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Industrial Trust home">
          <span className="brand-mark">IT</span>
          <span>INDUSTRIAL<span className="brand-muted"> / TRUST</span></span>
        </a>
        <div className="topbar-right">
          <span className={`connection ${error ? 'connection-down' : ''}`}>
            <span className="status-dot" />{error ? 'GATEWAY OFFLINE' : 'GATEWAY CONNECTED'}
          </span>
          <button className="button button-outline" onClick={() => {
            setShowProvision((visible) => !visible)
            setProvisionedToken('')
            setProvisionError('')
          }}>
            + Provision device
          </button>
        </div>
      </header>

      <section className="hero">
        <div>
          <div className="eyebrow"><span className="eyebrow-line" /> ZERO-TRUST OPERATIONS</div>
          <h1>Industrial intelligence.<br /><span>Verified at every step.</span></h1>
          <p>Real-time condition monitoring, device identity verification, and risk analysis for your connected assets.</p>
        </div>
        <div className="hero-index"><span>MONITOR</span><b>·</b><span>VERIFY</span><b>·</b><span>PROTECT</span></div>
      </section>

      {error && <div className="notice notice-error" role="status">{error}. Start the API and refresh to restore live monitoring.</div>}

      {showProvision && (
        <section className="provision-panel">
          <div className="section-heading">
            <div><span className="eyebrow">DEVICE IDENTITY</span><h2>Register a sensor</h2></div>
            <button className="close-button" onClick={() => setShowProvision(false)} aria-label="Close provisioning form">×</button>
          </div>
          <form className="provision-form" onSubmit={provisionDevice}>
            <label>Device ID<input name="deviceId" required pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,63}" placeholder="press-01" /></label>
            <label>Display name<input name="deviceName" required maxLength="100" placeholder="Press line temperature" /></label>
            <label>Admin API key<input name="adminKey" type="password" required autoComplete="off" /></label>
            <button className="button button-primary" disabled={provisioning}>{provisioning ? 'Registering…' : 'Register device'}</button>
          </form>
          {provisionError && <p className="form-error" role="alert">{provisionError}</p>}
          {provisionedToken && (
            <div className="token-notice" role="status">
              <strong>Copy this device token now.</strong> It is shown once and cannot be recovered.
              <code>{provisionedToken}</code>
            </div>
          )}
        </section>
      )}

      <section className="section">
        <div className="section-heading">
          <div><span className="eyebrow">LIVE TELEMETRY</span><h2>Plant overview</h2></div>
          <span className="updated-label">{loading ? 'Connecting…' : `Updated ${data.refreshedAt ? new Date(data.refreshedAt).toLocaleTimeString() : '—'}`}</span>
        </div>
        <div className="metric-grid">
          <Metric label="TEMPERATURE" value={latest?.temperature_c?.toFixed(1)} unit="°C" icon="◉" />
          <Metric label="VIBRATION" value={latest?.vibration_mm_s?.toFixed(2)} unit="mm/s" icon="⌁" />
          <Metric label="VOLTAGE" value={latest?.voltage_v?.toFixed(1)} unit="V" icon="ϟ" />
          <Metric label="CURRENT" value={latest?.current_a?.toFixed(2)} unit="A" icon="↗" />
        </div>
      </section>

      <section className="content-grid">
        <article className="panel trend-panel">
          <div className="panel-heading"><div><span className="eyebrow">SENSOR HISTORY</span><h3>Temperature trend</h3></div><span className="trend-tag">LIVE</span></div>
          <TrendChart records={data.telemetry} />
          <div className="chart-footnote">Last {data.telemetry.length} verified messages · polling every 5 seconds</div>
        </article>
        <article className="panel risk-panel">
          <div className="panel-heading"><div><span className="eyebrow">SECURITY POSTURE</span><h3>Risk summary</h3></div><span className={`risk-badge ${latestAnomaly ? 'risk-high' : 'risk-low'}`}>{latestAnomaly ? 'REVIEW' : 'NOMINAL'}</span></div>
          <div className="risk-stat"><strong>{data.summary.device_count ?? 0}</strong><span>registered assets</span></div>
          <div className="risk-stat"><strong>{data.summary.alerts_24h ?? 0}</strong><span>high-risk alerts · 24h</span></div>
          <div className="risk-detail">
            <span className="status-dot" />
            {latestAnomaly ? `${latestAnomaly.device_id} reported an anomaly` : 'No high-risk anomalies detected'}
          </div>
        </article>
      </section>

      <section className="content-grid lower-grid">
        <article className="panel">
          <div className="panel-heading"><div><span className="eyebrow">FLEET</span><h3>Registered devices</h3></div><span className="count-pill">{data.devices.length}</span></div>
          {data.devices.length ? (
            <div className="table-scroll"><table><thead><tr><th>DEVICE</th><th>STATUS</th><th>LAST SEEN</th><th>RISK</th></tr></thead>
              <tbody>{data.devices.map((device) => {
                const online = device.last_seen && clock - new Date(device.last_seen).getTime() < 60000
                return <tr key={device.device_id}>
                  <td><strong>{device.name}</strong><small>{device.device_id}</small></td>
                  <td><span className={`device-status ${online ? 'online' : ''}`}><i />{online ? 'ONLINE' : 'OFFLINE'}</span></td>
                  <td>{formatTime(device.last_seen)}</td>
                  <td><span className={`risk-text ${device.risk_level === 'high' ? 'text-high' : ''}`}>{device.risk_level || '—'}</span></td>
                </tr>
              })}</tbody></table></div>
          ) : <p className="empty-state">No sensors registered. Provision a device to begin.</p>}
        </article>

        <article className="panel alerts-panel">
          <div className="panel-heading"><div><span className="eyebrow">ANOMALY DETECTION</span><h3>Recent alerts</h3></div><span className="count-pill">{data.alerts.length}</span></div>
          {data.alerts.length ? data.alerts.slice(0, 4).map((alert) => (
            <div className="alert-item" key={alert.id}>
              <span className="alert-mark">!</span>
              <div><strong>{alert.device_id} · score {alert.anomaly_score}</strong><p>{alert.reasons.join(', ') || 'Unusual sensor reading'}</p><small>{formatTime(alert.received_at)}</small></div>
            </div>
          )) : <p className="empty-state">No anomalies recorded.</p>}
        </article>
      </section>

      <section className="section audit-section">
        <div className="section-heading"><div><span className="eyebrow">ZERO-TRUST CONTROLS</span><h2>Security audit trail</h2></div></div>
        <div className="panel audit-panel">
          {data.audit.length ? data.audit.slice(0, 6).map((entry) => (
            <div className="audit-row" key={entry.id}>
              <span className={`audit-indicator ${entry.outcome === 'denied' || entry.outcome === 'alert' ? 'audit-warning' : ''}`} />
              <time>{new Date(entry.timestamp).toLocaleTimeString()}</time>
              <strong>{entry.event.replaceAll('_', ' ')}</strong>
              <span>{entry.device_id || 'Gateway'}</span>
              <span className="audit-outcome">{entry.outcome}</span>
            </div>
          )) : <p className="empty-state">Audit events will appear after the first device action.</p>}
        </div>
      </section>

      <footer><span>BENCH-SCALE IIoT SECURITY PROTOTYPE</span><span>DEVICE IDENTITY · MESSAGE VALIDATION · RISK ANALYSIS</span></footer>
    </main>
  )
}

export default App
