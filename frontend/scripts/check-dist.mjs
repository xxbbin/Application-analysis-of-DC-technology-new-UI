import { readFile, readdir, stat } from 'node:fs/promises'

const root = new URL('../dist/', import.meta.url)
const index = await readFile(new URL('index.html', root), 'utf8')
const cdn = /(?:^|[./\\@])(?:unpkg\.(?:com|dev)|jsdelivr\.(?:net|com)|cdnjs\.[\w.-]+|fonts\.(?:googleapis|gstatic)\.com|ajax\.googleapis\.com|cdn\.bootcdn\.[\w.-]+|(?:cdn|esm)\.sh|cdn\.skypack\.dev|cdn\.jsdmirror\.com|cdn\.staticfile\.[\w.-]+|cdn\.bootcss\.com|cdn\.cloudflare\.com|cdn\.tailwindcss\.com)\b/i
const cdnHost = /(?:https?:)?\/\/(?:[\w-]+\.)*(?:cdn\d*\.[\w-]+\.[\w.-]+|[\w-]+\.cloudfront\.net|[\w-]+\.akamaized\.net|[\w-]+\.fastly\.net)(?=[:/?"'\s]|$)/i
const externalAsset = /<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*["']?\s*(?:[a-z][\w+.-]*:)?\/\//i
const externalCss = /(?:\burl\(\s*|@import\s+)(?:["']\s*)?(?:https?:)?\/\//i
const externalModule = /\b(?:import\s*\(\s*|import\s+|from\s*)["'](?:https?:)?\/\//i
const entries = []
for (const match of index.matchAll(/<(script|link)\b[^>]*\b(?:src|href)=["']([^"']+)["'][^>]*>/gi)) {
  const [, tag, path] = match
  if (!/^\.?\/?assets\/[\w.-]+$/.test(path)) throw new Error(`Invalid bundled asset: ${path}`)
  const file = await stat(new URL(path.replace(/^\//, ''), root))
  if (!file.isFile() || !file.size) throw new Error(`Empty bundled asset: ${path}`)
  entries.push(tag)
}
if (!entries.includes('script') || !entries.includes('link')) throw new Error('Missing bundled JS or CSS entry')

for (const path of await readdir(root, { recursive: true })) {
  if (!/\.(?:html|css|m?js|json|svg|map|webmanifest)$/i.test(path)) continue
  const source = await readFile(new URL(path.replaceAll('\\', '/'), root), 'utf8')
  const normalized = source.replace(/\\\//g, '/').replace(/&colon;/gi, ':')
  if (cdn.test(normalized) || cdnHost.test(normalized) || externalAsset.test(normalized) ||
      externalCss.test(normalized) || externalModule.test(normalized)) {
    throw new Error(`Public CDN or external asset reference found in ${path}`)
  }
}
console.log('Local JS/CSS entries verified. Zero public CDN references.')
