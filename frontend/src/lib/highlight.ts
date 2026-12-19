// A small rehype plugin that colors code blocks with only the languages in highlightLanguages.ts.
// (rehype-highlight always bundles its ~37 default languages, even when told to use fewer.)
import type { Element, ElementContent, Root, RootContent } from 'hast'
import { createLowlight } from 'lowlight'
import { HIGHLIGHT_LANGUAGES } from './highlightLanguages'

const lowlight = createLowlight(HIGHLIGHT_LANGUAGES)

function textOf(node: ElementContent): string {
  if (node.type === 'text') return node.value
  if (node.type === 'element') return node.children.map(textOf).join('')
  return ''
}

function languageOf(code: Element): string | null {
  const classes = code.properties.className
  const list = Array.isArray(classes) ? classes : []
  for (const name of list) {
    const match = String(name).match(/^(?:lang|language)-(.+)$/)
    if (match) return match[1].toLowerCase()
  }
  return null
}

function visit(node: Root | RootContent, parent: Element | null) {
  if (node.type !== 'root' && node.type !== 'element') return
  if (node.type === 'element' && node.tagName === 'code' && parent?.tagName === 'pre') {
    const language = languageOf(node)
    // Unknown or missing language: leave the block plain.
    if (language && lowlight.registered(language)) {
      const tree = lowlight.highlight(language, node.children.map(textOf).join(''))
      node.children = tree.children as ElementContent[]
      const classes = Array.isArray(node.properties.className) ? node.properties.className : []
      node.properties.className = [...classes, 'hljs']
    }
    return
  }
  for (const child of node.children) visit(child, node.type === 'element' ? node : null)
}

export function rehypeHighlightCode() {
  return (tree: Root) => visit(tree, null)
}
