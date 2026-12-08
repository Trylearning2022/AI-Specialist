// Sao chép văn bản. navigator.clipboard chỉ có trong ngữ cảnh an toàn (HTTPS, localhost);
// khi truy cập qua HTTP bằng IP trong mạng nội bộ, dùng cách dự phòng execCommand('copy').
export async function copyText(text) {
  const t = String(text ?? '')
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try { await navigator.clipboard.writeText(t); return true } catch { /* dùng cách dự phòng */ }
  }
  const ta = document.createElement('textarea')
  ta.value = t
  ta.setAttribute('readonly', '')
  ta.style.cssText = 'position:fixed;top:-1000px;left:-1000px;opacity:0'
  document.body.appendChild(ta)
  ta.select()
  let ok = false
  try { ok = document.execCommand('copy') } catch { ok = false }
  document.body.removeChild(ta)
  return ok
}
