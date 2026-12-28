type StatTileProps = {
  label: string
  value: string
  note: string // a short line under the value that says what it is based on
}

// One headline number on the dashboard.
function StatTile({ label, value, note }: StatTileProps) {
  return (
    <div className="stat-tile">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      <div className="stat-note">{note}</div>
    </div>
  )
}

export default StatTile
