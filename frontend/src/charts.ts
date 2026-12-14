import { noDataColor, num, pct, signedPct } from './presentation'
import type { CurvePoint, Phase, PhaseYAxis } from './types'

export const plot = { left: 60, top: 14, width: 500, height: 208, right: 560, bottom: 222 }
export const chartColors = ['#3366a1', '#00847b', '#8d56a9', '#ba611b', '#bb4667', '#5d7d20']
export const systemColors: Record<string, string> = { AC: '#648fc4', DC: '#a85896', HYBRID: '#bd7b31' }

function inferredBounds(values: number[]) {
  const first = values[0]
  const last = values.at(-1)!
  return [first - (values.length > 1 ? (values[1] - first) / 2 : .5),
    last + (values.length > 1 ? (last - values[values.length - 2]) / 2 : .5)] as const
}

function intervals(values: number[], bounds?: readonly [number, number]) {
  if (!values.length) return []
  const [lower, upper] = bounds ?? inferredBounds(values)
  const edges = [lower, ...values.slice(1).map((value, i) => (values[i] + value) / 2), upper]
  return values.map((_, index) => [
    (edges[index] - lower) / (upper - lower), (edges[index + 1] - lower) / (upper - lower),
  ] as const)
}

function phaseRows(phase: Phase, axis: PhaseYAxis) {
  const values = phase.y_values?.length ? phase.y_values
    : (axis === 'dc_converter_cost_scale' ? phase.dc_converter_cost_scales ?? [] : phase.dc_penetrations)
  return values.map((value, row) => ({ value, row })).sort((a, b) => a.value - b.value)
    .filter(({ value }, index, sorted) => index === 0 || value !== sorted[index - 1].value)
}

export function phaseYCoordinate(phase: Phase, value: number): number | null {
  if (phase.y_axis !== 'dc_converter_cost_scale' || !Number.isFinite(value) || !phase.load_densities.length) return null
  const values = phaseRows(phase, phase.y_axis).map(row => row.value)
  if (!values.length) return null
  const [lower, upper] = inferredBounds(values)
  if (value < lower || value > upper) return null
  return plot.bottom - (value - lower) / (upper - lower) * plot.height
}

export function phaseCells(phase: Phase, grayFraction: number) {
  const xs = intervals(phase.load_densities)
  const axis = phase.y_axis ?? 'dc_penetration'
  const isCost = axis === 'dc_converter_cost_scale'
  const rows = phaseRows(phase, axis)
  const coordinates = rows.map(row => row.value)
  const ys = intervals(coordinates, isCost ? undefined : [0, 1])
  return rows.flatMap(({ value, row }, index) => phase.load_densities.map((density, col) => {
    const [x1, x2] = xs[col]
    const [y1, y2] = ys[index]
    const sequence = phase.best_sequence_grid[row]?.[col] ?? null
    const system = phase.best_system_grid[row]?.[col] ?? ''
    const advantage = phase.dc_advantage_pct_grid[row]?.[col] ?? null
    return {
      id: row + ':' + col, density, axis, value, sequence, advantage, color: systemColors[system] ?? noDataColor,
      gray: advantage !== null && Math.abs(advantage) <= 100 * grayFraction + 1e-10,
      x: plot.left + x1 * plot.width, y: plot.bottom - y2 * plot.height,
      width: (x2 - x1) * plot.width, height: (y2 - y1) * plot.height,
    }
  }))
}

export const phaseValueLabel = (axis: PhaseYAxis, value: number, digits = 0) =>
  axis === 'dc_converter_cost_scale' ? value.toFixed(2) + '×' : pct(value, digits)

export function phaseCaption(cell: ReturnType<typeof phaseCells>[number], sequenceName: string) {
  return num(cell.density) + ' MW/km² · ' + phaseValueLabel(cell.axis, cell.value, 1) + ' · ' + (cell.sequence ? sequenceName : '无可行方案')
    + ' · 含直流方案费用优势 ' + signedPct(cell.advantage) + (cell.gray ? ' · 临界灰区' : '')
}

export function densityCurve(input: CurvePoint[]) {
  const points = [...input].sort((a, b) => a.load_density_mw_km2 - b.load_density_mw_km2)
  const sequences = [...new Set(points.flatMap(point => Object.keys(point.costs_by_sequence_wan_km2_yr)))]
    .filter(sequence => points.some(point => point.costs_by_sequence_wan_km2_yr[sequence] != null))
  const values = points.flatMap(point => Object.values(point.costs_by_sequence_wan_km2_yr)).filter(x => x != null)
  const min = Math.min(0, ...values)
  const max = Math.max(1, ...values)
  const first = points[0]?.load_density_mw_km2 ?? 0
  const span = (points.at(-1)?.load_density_mw_km2 ?? 0) - first
  const xAt = (point: CurvePoint) => plot.left + (span ? (point.load_density_mw_km2 - first) / span : .5) * plot.width
  const lines = sequences.map((sequence, i) => {
    const vertices = points.flatMap(point => {
      const value = point.costs_by_sequence_wan_km2_yr[sequence]
      return value == null ? [] : [{ x: xAt(point), y: plot.bottom - (value - min) / (max - min) * plot.height, value, point }]
    })
    let penDown = false
    let index = 0
    const commands = points.map(point => {
      if (point.costs_by_sequence_wan_km2_yr[sequence] == null) {
        penDown = false
        return ''
      }
      const vertex = vertices[index++]
      const command = (penDown ? 'L' : 'M') + vertex.x + ',' + vertex.y
      penDown = true
      return command
    })
    return { sequence, vertices, path: commands.filter(Boolean).join(' '), color: chartColors[i % chartColors.length] }
  })
  return { points: points.map(point => ({ point, x: xAt(point) })), lines,
    ticks: Array.from({ length: 5 }, (_, i) => ({ value: min + (max - min) * i / 4, y: plot.bottom - plot.height * i / 4 })) }
}
