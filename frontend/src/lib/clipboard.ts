/**
 * Copy text; returns whether it worked. Browsers only offer navigator.clipboard on https:// and
 * localhost, so on a plain http:// site this falls back to copying from a hidden text box.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // not allowed: try the fallback
  }
  const box = document.createElement('textarea')
  box.value = text
  box.readOnly = true // no on-screen keyboard
  box.style.cssText = 'position:fixed;top:0;left:0;opacity:0;font-size:16px'
  document.body.append(box)
  box.select()
  box.setSelectionRange(0, text.length) // iPhone
  try {
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    box.remove()
  }
}
