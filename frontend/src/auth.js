// Xác thực: Keycloak (OIDC, PKCE) trong vận hành; tài khoản thử nghiệm khi AUTH_MODE=dev.
import Keycloak from 'keycloak-js'
import { reactive } from 'vue'

export const auth = reactive({ ready: false, mode: 'oidc', user: null, devUsers: [], error: '' })
let kc = null

// keycloak-js dùng crypto.randomUUID() cho state/nonce. Hàm này chỉ có trong ngữ cảnh an toàn (HTTPS, localhost);
// khi truy cập qua HTTP bằng IP (AI_HTTP_MODE=serve) bổ sung bằng crypto.getRandomValues (có ở mọi ngữ cảnh), UUID v4.
if (globalThis.crypto?.getRandomValues && typeof globalThis.crypto.randomUUID !== 'function') {
  Object.defineProperty(globalThis.crypto, 'randomUUID', {
    configurable: true,
    value: () => {
      const b = globalThis.crypto.getRandomValues(new Uint8Array(16))
      b[6] = (b[6] & 0x0f) | 0x40
      b[8] = (b[8] & 0x3f) | 0x80
      const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
      return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
    },
  })
}

export async function initAuth() {
  const cfg = await fetch('/api/config').then((r) => r.json())
  auth.mode = cfg.auth_mode
  if (cfg.auth_mode === 'dev') {
    auth.devUsers = cfg.dev_users
    const saved = sessionStorage.getItem('devUser')
    if (saved) await loadMe()
    auth.ready = true
    return
  }
  const issuer = new URL(cfg.oidc_issuer)
  const [, base, realm] = issuer.pathname.match(/^(.*)\/realms\/([^/]+)/) || []
  kc = new Keycloak({ url: issuer.origin + base, realm, clientId: cfg.oidc_client_id })
  // PKCE cần Web Crypto (crypto.subtle), chỉ có khi truy cập qua HTTPS hoặc localhost.
  // Truy cập qua HTTP bằng IP (AI_HTTP_MODE=serve): tắt PKCE ở cả trình duyệt và client Keycloak (set-public-url.sh).
  const pkce = window.isSecureContext && !!window.crypto?.subtle ? 'S256' : false
  await kc.init({ onLoad: 'login-required', pkceMethod: pkce, checkLoginIframe: false })
  setInterval(() => kc.updateToken(60).catch(() => kc.login()), 30000)
  await loadMe()
  auth.ready = true
}

export async function token() {
  if (auth.mode === 'dev') return 'dev-' + (sessionStorage.getItem('devUser') || '')
  await kc.updateToken(30)
  return kc.token
}

export async function devLogin(name) {
  sessionStorage.setItem('devUser', name)
  await loadMe()
}

export function logout() {
  if (auth.mode === 'dev') { sessionStorage.removeItem('devUser'); auth.user = null; return }
  kc.logout({ redirectUri: location.origin })
}

async function loadMe() {
  const r = await fetch('/api/me', { headers: { Authorization: 'Bearer ' + (await token()) } })
  if (!r.ok) { auth.user = null; auth.error = 'Đăng nhập không thành công'; return }
  auth.user = await r.json()
}

export const has = (...roles) => !!auth.user && roles.some((r) => auth.user.roles.includes(r))

// 1.6.0: quyền chức năng, danh mục dữ liệu (máy chủ tính theo vai trò của tài khoản – aicommon/authz.py)
export const can = (...perms) => !!auth.user && perms.some((p) => (auth.user.perms || []).includes(p))
export const catOk = (c) => !!auth.user && (!(auth.user.cats || []).length || auth.user.cats.includes(c))
export const napOk = (c) => can('du_lieu_nap') && (!(auth.user.nap || []).length || auth.user.nap.includes(c))
export const matOk = () => !!auth.user && can('kho_mat') && auth.user.effective_clearance >= 1
