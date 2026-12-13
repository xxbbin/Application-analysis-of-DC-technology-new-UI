import reference from '../data/v8Reference.json'
import type { DensityPreset, LoadVector, MixComponent } from './types.ts'

interface Prototype {
  wordRow: number
  codes: string[]
  weightPct: LoadVector
  near: LoadVector
  far: LoadVector
  status: 'active' | 'excluded' | 'zero' | 'pending'
}

const prototype = (wordRow: number, codes: string, weightPct: LoadVector,
  near: LoadVector, far: LoadVector, status: Prototype['status'] = 'active'): Prototype =>
  ({ wordRow, codes: codes.split(' '), weightPct, near, far, status })

const NO_LOAD: LoadVector = [0, 0, 0, 0, 100]
const ZERO: LoadVector = [0, 0, 0, 0, 0]

// Word §3.1, in source order. The final two columns are calibrated alpha percentages
// for reproducing the published recommendations, using §2.2 as the starting ranges.
export const PROTOTYPES: readonly Prototype[] = [
  prototype(1, 'B42', [92, 2, 2, 2, 2], [94.89, 30, 0, 5, 0], [97.5, 70, 50, 85, 10]),
  prototype(2, 'S4 S41', [80, 3, 6, 6, 5], [94.94, 25, 0, 5, 0], [97.19, 65, 45, 80, 12]),
  prototype(3, 'U15', [2, 65, 28, 2, 3], [75, 85.54, 10, 5, 0], [90, 99.78, 48, 80, 10]),
  prototype(4, 'S2', [0, 55, 25, 8, 12], [0, 100, 0, 0, 0], [0, 100, 45.6, 85, 15]),
  prototype(5, 'B41', [50, 5, 15, 15, 15], [90, 20, 0, 0, 0], [98, 60, 53.33, 85, 15]),
  prototype(6, 'S42', [65, 5, 5, 15, 10], [55, 25, 0, 0, 0], [90.38, 60, 45, 80, 10]),
  prototype(7, 'U22', [35, 2, 3, 5, 55], [90, 25, 0, 0, 0], [98, 60, 40, 75, 4.64]),
  prototype(8, 'W0', [30, 5, 25, 10, 30], [85, 30, 0, 0, 0], [95, 70, 54, 75, 10]),
  prototype(9, 'S3', [30, 8, 35, 15, 12], [80, 25, 0, 0, 0], [90, 70, 49.86, 85, 10]),
  prototype(10, 'H23', [25, 5, 5, 10, 55], [86, 30, 0, 0, 0], [95, 60, 45, 85, 15.45]),
  prototype(11, 'M0', [12, 30, 30, 13, 15], [75, 30, 0, 0, 0], [90, 75, 50.17, 80, 15]),
  prototype(12, 'H93', [15, 20, 38, 17, 10], [75, 28.75, 0, 0, 0], [90, 75, 41.84, 80, 10]),
  prototype(13, 'A36', [10, 28, 38, 14, 10], [70, 28.57, 0, 0, 0], [90, 75, 43.42, 75, 10]),
  prototype(14, 'S9', [20, 5, 10, 20, 45], [70, 20, 0, 0, 0], [85, 50, 40, 80, 12.22]),
  prototype(15, 'G1 G3 ROAD', [15, 5, 0, 75, 5], [70, 25, 0, 4.33, 0], [90, 50, 0, 75, 15]),
  prototype(16, 'B2 A1', [10, 22, 42, 16, 10], [70, 21.59, 0, 0, 0], [85, 67.55, 48, 78, 10]),
  prototype(17, 'M1', [10, 20, 25, 10, 35], [70, 25, 0, 0, 0], [85, 70, 40, 75, 20]),
  prototype(18, 'R52', [15, 10, 38, 20, 17], [60, 20, 0, 0, 0], [85, 60, 40.53, 75, 5]),
  prototype(19, 'B B1 A2 A4 H91 B9', [12, 10, 43, 20, 15], [65, 22, 0, 0, 0], [85, 65, 46.05, 80, 10]),
  prototype(20, 'A3 A31', [8, 20, 37, 20, 15], [70, 22, 0, 0, 0], [85, 65, 38.04, 75, 7.5]),
  prototype(21, 'A5', [8, 15, 37, 15, 25], [65, 25.33, 0, 0, 0], [80, 40.67, 25, 75, 0]),
  prototype(22, 'B6', [10, 8, 42, 18, 22], [60, 25, 0, 0, 0], [80, 65, 40, 75, 11.36]),
  prototype(23, 'H4', [8, 15, 35, 15, 27], [60, 21.33, 0, 0, 0], [65, 45, 25, 50, 6.67]),
  prototype(24, 'U14', [2, 5, 85, 3, 5], [75, 20, 4.12, 0, 0], [90, 65, 44.94, 75, 10]),
  prototype(25, 'R2', [18, 8, 38, 16, 20], [25, 6.25, 0, 0, 0], [85, 30, 25, 45, 3]),
  prototype(26, 'A32 A33 A34 R53 A6', [5, 10, 40, 28, 17], [25, 27.5, 0, 0, 0], [85, 60, 35, 74.11, 0]),
  prototype(27, 'U11 U13 U21 U31 U9 H3', [5, 5, 5, 5, 80], [60, 20, 0, 0, 0], [85, 60, 40, 75, 10]),
  prototype(28, 'H14', [12, 5, 38, 18, 27], [15, 4, 0, 0, 0], [65, 30, 17.34, 35, 3]),
  // The three non-modelled rows have no Word weights. OT is a non-computing placeholder.
  prototype(29, 'U12', NO_LOAD, ZERO, ZERO, 'excluded'),
  prototype(30, 'G2 A7 E1 E2 E9', NO_LOAD, ZERO, ZERO, 'zero'),
  prototype(31, 'H6', NO_LOAD, ZERO, ZERO, 'pending'),
]

interface MixGroup {
  codes: string[]
  name: string
  parts: MixComponent[]
  wordRow: number
}

const mix = (wordRow: number, code: string, name: string, shares: Record<string, number>): MixGroup =>
  ({ wordRow, codes: code.split(' '), name, parts: Object.entries(shares).map(([code, share]) => ({ code, share })) })

export const MIX_GROUPS: readonly MixGroup[] = [
  mix(1, 'S41+S42', '公交场站＋社会停车场', { S41: .5, S42: .5 }),
  mix(2, 'R52+S41', '二级邻里中心＋公交场站', { R52: .5, S41: .5 }),
  mix(3, 'B+S42+U15', '商业服务业＋停车场＋通信', { B: .45, S42: .25, U15: .30 }),
  mix(4, 'B1+B6+R2+B2+H93', '商旅居办口岸综合体', { B1: .20, B6: .15, R2: .20, B2: .25, H93: .20 }),
  mix(5, 'B1+B6', '商业＋旅馆业', { B1: .60, B6: .40 }),
  mix(6, 'A4+B6', '体育＋旅馆业', { A4: .50, B6: .50 }),
  mix(7, 'BR', '商住混合用地', { B1: .35, R2: .65 }),
  // The school components share a single prototype. Equal splits also support per-code edits.
  { ...mix(8, 'A33+A34 A34+R53', '中小学／幼托组合', {}), parts: [] },
]

const sourceRows: Record<string, { name: string; high: number; gbReference: string }> = reference.densityRows
export const CODE_ALIASES: Readonly<Record<string, string>> = { ...reference.aliases }
const token = (value: string) => value.normalize('NFKC').trim().toUpperCase().replace(/\s+/g, '')
const mixKey = (value: string) => value.split('+').sort().join('+')
const mixNames = new Map(MIX_GROUPS.flatMap(group => group.codes.map(code => [mixKey(code), code] as const)))

export function normalizeCode(code: string, name = ''): string {
  const raw = token(code)
  if (raw === 'A1(A2)' || raw === 'A1/A2') return 'A2'
  if (raw === '城市道路') return 'ROAD'
  const normalized = raw.split('+').map(part => Object.hasOwn(CODE_ALIASES, part) ? CODE_ALIASES[part] : part).join('+')
  if (normalized === 'A1' && /文化/.test(name)) return 'A2'
  return mixNames.get(mixKey(normalized)) ?? normalized
}

function midpoint(value: string): number | undefined {
  const range = /^(\d+(?:\.\d+)?)(?:-(\d+(?:\.\d+)?))?(?:\s|$)/.exec(value)
  if (!range) return undefined
  return (Number(range[1]) + Number(range[2] ?? range[1])) / 2
}

export interface CatalogEntry {
  code: string
  name: string
  prototype?: Prototype
  parts?: MixComponent[]
  mixedWordRow?: number
  density: Record<DensityPreset, number | null>
  densityBasis: 'GB 区间中值' | '专项估算' | '混合加权' | '终端负荷排除'
}

const singleEntries: CatalogEntry[] = PROTOTYPES.flatMap(p => p.codes.map(code => {
  const { name, high, gbReference } = sourceRows[code] ?? { name: '城市道路', high: .2, gbReference: '0.1-0.3' }
  const gb = midpoint(gbReference)
  const excluded = p.status === 'excluded' || p.status === 'zero'
  return {
    code, name, prototype: p,
    // Preserve the raw V8 value here. Terminal-model exclusions are enforced by the calculator.
    density: { gb50293: excluded ? 0 : gb ?? high, v8_high_intensity: high },
    densityBasis: excluded ? '终端负荷排除' : gb === undefined || code === 'ROAD' ? '专项估算' : 'GB 区间中值',
  }
}))

const singlesByCode = new Map(singleEntries.map(entry => [entry.code, entry]))
const mixedEntries: CatalogEntry[] = MIX_GROUPS.flatMap(group => group.codes.map(code => {
  const parts = group.parts.length ? group.parts : code.split('+').map(part => ({ code: part, share: .5 }))
  const weighted = (preset: DensityPreset) => parts.reduce((sum, part) =>
    sum + part.share * (singlesByCode.get(part.code)?.density[preset] ?? 0), 0)
  return {
    code, name: group.wordRow === 8 ? code === 'A33+A34' ? '初级中学＋小学' : '小学＋幼托' : group.name,
    parts, mixedWordRow: group.wordRow,
    density: {
      gb50293: code === 'BR' ? ((singlesByCode.get('B')?.density.gb50293 ?? 0) +
        (singlesByCode.get('R2')?.density.gb50293 ?? 0)) / 2 : weighted('gb50293'),
      v8_high_intensity: sourceRows[code]?.high ?? weighted('v8_high_intensity'),
    },
    densityBasis: '混合加权',
  }
}))

export const LANDUSE_CATALOG = [...singleEntries, ...mixedEntries]
export const CATALOG_BY_CODE: ReadonlyMap<string, CatalogEntry> = new Map(LANDUSE_CATALOG.map(entry => [entry.code, entry]))
export const COOLING_CODES: ReadonlySet<string> = new Set(['B', 'B1', 'B2', 'A1', 'B6', 'H93'])
export const LOW_BASE_CODES: ReadonlySet<string> = new Set(['G1', 'G3', 'ROAD'])
