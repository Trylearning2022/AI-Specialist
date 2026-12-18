<template>
  <!-- Nạp tài liệu vào Kho dữ liệu – trình hướng dẫn 4 bước (1.6.0):
       1. Loại tài liệu → 2. Chọn tệp / thư mục → 3. Kiểm tra, xác nhận → 4. Theo dõi kết quả.
       Bên dưới: tải lần lượt từng tệp (3 tệp song song); nhiều tệp / thư mục → một LÔ (máy chủ đánh dấu bản nháp, duyệt cả lô). -->
  <div class="card wz">
    <div class="row wz-head">
      <h3 class="grow"><Icon name="upload" :size="16" /> Nạp tài liệu</h3>
      <button v-if="!running" class="icon-btn" title="Đóng" @click="$emit('close')"><Icon name="x" /></button>
    </div>
    <ol class="wz-steps">
      <li v-for="(t, i) in STEPS" :key="t" :class="{ on: step === i + 1, done: step > i + 1 }">
        <span class="wz-n">{{ step > i + 1 ? '✓' : i + 1 }}</span>{{ t }}</li>
    </ol>

    <!-- ============ Bước 1: loại tài liệu ============ -->
    <div v-if="step === 1">
      <p class="muted small">Tài liệu thuộc loại nào? Mỗi loại được hệ thống dùng theo cách khác nhau khi trả lời, soạn văn bản.</p>
      <div class="wz-cats">
        <button v-for="c in cats" :key="c.id" :class="['wz-cat', { on: cur?.id === c.id }]" @click="choose(c)">
          <span class="hub-ico"><Icon :name="c.icon" :size="18" /></span>
          <span><b>{{ c.ten }}</b><span class="small">{{ c.huong_dan }}</span>
            <span v-if="c.vi_du" class="muted small">Ví dụ: {{ c.vi_du }}</span></span>
        </button>
      </div>
      <p v-if="!cats.length" class="empty">Tài khoản chưa được cấp quyền nạp tài liệu vào danh mục nào.</p>
    </div>

    <!-- ============ Bước 2: chọn tệp / thư mục ============ -->
    <div v-if="step === 2">
      <p class="small"><b>{{ cur.ten }}</b> – {{ cur.luu_tru ? 'nên chọn CẢ THƯ MỤC kho (thư mục con cấp 1 là cơ quan, cấp 2 là chủ đề).' : 'chọn một hoặc nhiều tệp, hoặc cả thư mục.' }}</p>
      <div :class="['drop', { over }]" @dragover.prevent="over = true" @dragleave="over = false" @drop.prevent="onDrop">
        <Icon name="upload" :size="26" />
        <p style="margin:.4rem 0 .5rem"><b>Kéo thả tệp hoặc thư mục vào đây</b></p>
        <div class="row" style="justify-content:center">
          <button class="btn sm" @click.stop="fi.click()"><Icon name="file" :size="14" /> Chọn tệp</button>
          <button class="btn sm" @click.stop="di.click()"><Icon name="folder" :size="14" /> Chọn thư mục</button>
        </div>
        <p class="small" style="margin:.5rem 0 0">{{ extText }}</p>
      </div>
      <input ref="fi" type="file" multiple hidden :accept="accept" @change="onPick" />
      <input ref="di" type="file" multiple hidden webkitdirectory directory @change="onPick" />
      <div v-if="picked.length || skipped.length" class="wz-sum">
        <span class="tag ok">{{ picked.length }} tệp sẽ nạp</span>
        <span v-if="root" class="muted small"><Icon name="folder" :size="12" /> Thư mục “{{ root }}”</span>
        <details v-if="skipped.length" class="small"><summary>{{ skipped.length }} tệp bỏ qua</summary>
          <div v-for="x in skipped.slice(0, 50)" :key="x.path" class="muted">{{ x.path }} – {{ x.ly_do }}</div></details>
        <details class="small"><summary>Danh sách tệp</summary>
          <div v-for="x in picked.slice(0, 200)" :key="x.path" class="muted">{{ x.path }}</div>
          <div v-if="picked.length > 200" class="muted">… và {{ picked.length - 200 }} tệp khác</div></details>
      </div>
      <div class="form-grid up-opts">
        <label v-if="cur.loai_chon">Loại tài liệu <select v-model="loai"><option v-for="(v, k) in cur.loai_chon" :key="k" :value="k">{{ v }}</option></select></label>
        <label v-if="cur.luu_tru && root">Thư mục đã chọn là
          <select v-model="cap"><option value="goc">Kho gốc (thư mục con cấp 1 = cơ quan)</option>
            <option value="co_quan">Thư mục của một cơ quan (tên thư mục = cơ quan)</option></select></label>
        <label v-if="cur.mat">Độ mật <select v-model.number="doMat"><option v-for="i in levels" :key="i" :value="i">{{ DO_MAT[i] }}</option></select></label>
      </div>
      <details class="wz-adv"><summary class="small">Tùy chọn nâng cao</summary>
        <div class="form-grid up-opts">
          <label>Phạm vi đơn vị được xem <input v-model="donVi" placeholder="chung, hoặc mã phòng ban – cách nhau dấu phẩy" /></label>
        </div>
        <label class="small row"><input v-model="tatCa" type="checkbox" /> Nạp cả PDF, ODT, RTF, MD, TXT
          <span class="muted">(mặc định {{ cur.luu_tru ? 'chỉ .docx, .doc' : 'các định dạng văn bản thông dụng' }})</span></label>
      </details>
    </div>

    <!-- ============ Bước 3: kiểm tra, xác nhận ============ -->
    <div v-if="step === 3">
      <table class="wz-conf">
        <tr><th>Loại tài liệu</th><td>{{ cur.ten }}{{ cur.loai_chon && loai !== '' ? ' – ' + cur.loai_chon[loai] : '' }}</td></tr>
        <tr><th>Số tệp</th><td><b>{{ picked.length }}</b>{{ root ? ` (thư mục “${root}”)` : '' }}{{ skipped.length ? ` · bỏ qua ${skipped.length} tệp` : '' }}</td></tr>
        <tr><th>Độ mật</th><td>{{ DO_MAT[doMat] }}<span v-if="cur.mat" class="muted small"> – lưu ở kho Mật riêng</span></td></tr>
        <tr><th>Ai được xem</th><td>{{ donVi === 'chung' ? 'Mọi phòng ban (dùng chung)' : donVi }}</td></tr>
        <tr><th>Sau khi tải lên</th><td>
          <span v-if="cur.hai_cap">Chờ duyệt hai cấp (hai cán bộ khác nhau) tại “Tiến trình nạp, kiểm duyệt”.</span>
          <template v-else-if="canReview"><label class="small row"><input v-model="duyet" type="checkbox" /> Duyệt luôn sau khi hệ thống xử lý xong</label>
            <span v-if="!duyet" class="muted small">Không chọn: tài liệu chờ kiểm duyệt.</span></template>
          <span v-else>Chờ cán bộ kiểm duyệt trước khi được dùng để trả lời.</span>
          <div v-if="cur.luu_tru" class="muted small">Các phiên bản gần trùng trong cùng thư mục: giữ bản chính, còn lại đánh dấu bản nháp. Tệp đã nạp trước đây được bỏ qua.</div>
        </td></tr>
      </table>
      <p class="muted small">Văn bản có ký hiệu “M” trong khối Nơi nhận được tự nâng độ mật và chuyển vào kho Mật. Độ mật tối đa hệ thống xử lý:
        {{ DO_MAT[auth.user.system_max_clearance] }}.</p>
    </div>

    <!-- ============ Bước 4: theo dõi ============ -->
    <div v-if="step === 4" class="up-prog">
      <div class="row small"><b class="grow">{{ prog.phase }}</b><span>{{ prog.done }}/{{ prog.total }} tệp
        <template v-if="prog.dup"> · {{ prog.dup }} trùng (bỏ qua)</template><template v-if="prog.err"> · {{ prog.err }} lỗi</template></span></div>
      <div class="tc-bar"><i :style="{ width: Math.round((prog.done / (prog.total || 1)) * 100) + '%' }" /></div>
      <div v-if="batch" class="up-batch small">
        <span :class="['tag', BST[batch.status]?.cls]">{{ BST[batch.status]?.label || batch.status }}</span>
        <span v-for="(n, s) in batch.dem" :key="s" class="muted">{{ PLAIN[s] || STATUS[s] || s }}: <b>{{ n }}</b></span>
        <span v-if="batch.stats?.ban_nhap" class="muted">Bản nháp: <b>{{ batch.stats.ban_nhap }}</b></span>
        <button class="btn ghost sm" @click="csv"><Icon name="download" :size="13" /> Báo cáo CSV</button>
      </div>
      <p v-if="batch?.error" class="err small">{{ batch.error }}</p>
      <details v-if="errors.length" class="small"><summary>{{ errors.length }} tệp lỗi tải lên</summary>
        <div v-for="e in errors" :key="e.tep">{{ e.tep }}: {{ e.ly_do }}</div></details>
      <p v-if="!running" class="muted small">Tiếp theo: tài liệu ở trạng thái “Chờ kiểm duyệt” cần cán bộ kiểm duyệt duyệt tại thẻ
        <router-link to="/du-lieu?tab=xu-ly">Tiến trình nạp, kiểm duyệt</router-link> trước khi được dùng.</p>
    </div>

    <!-- ============ Điều hướng ============ -->
    <div class="row wz-nav">
      <button v-if="step > 1 && step < 4" class="btn ghost sm" @click="step--"><Icon name="left" :size="14" /> Quay lại</button>
      <span class="grow" />
      <button v-if="step === 2" class="btn" :disabled="!picked.length" @click="step = 3">Tiếp tục <Icon name="right" :size="14" /></button>
      <button v-if="step === 3" class="btn" @click="start"><Icon name="upload" :size="15" /> Bắt đầu nạp {{ picked.length }} tệp</button>
      <template v-if="step === 4 && !running">
        <button class="btn ghost sm" @click="again">Nạp tiếp</button>
        <button class="btn sm" @click="$emit('close')">Xong</button>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import { api } from '../api'
import { auth, has } from '../auth'
import { DO_MAT, STATUS } from '../md'
import { toast } from '../ui'
import Icon from './Icon.vue'

const props = defineProps({ cats: { type: Array, required: true }, start: { type: String, default: '' } })
const emit = defineEmits(['done', 'close'])
const STEPS = ['Loại tài liệu', 'Chọn tệp, thư mục', 'Kiểm tra, xác nhận', 'Theo dõi kết quả']
const EXT_DOC = ['.docx', '.doc']
const EXT_MORE = ['.pdf', '.odt', '.rtf', '.md', '.txt']
const EXT_ALL = ['.pdf', '.doc', '.docx', '.xlsx', '.pptx', '.html', '.htm', '.md', '.txt', '.csv', '.png', '.jpg', '.jpeg', '.tif', '.tiff']
const BST = { dang_tai: { label: 'Đang tải lên', cls: '' }, dang_xu_ly: { label: 'Hệ thống đang xử lý', cls: 'b' },
  dang_duyet: { label: 'Đang duyệt cả lô', cls: 'b' }, xong: { label: 'Hoàn thành', cls: 'ok' }, loi: { label: 'Lỗi', cls: 'err' } }
const PLAIN = { moi: 'Chờ xử lý', dang_xu_ly: 'Đang xử lý', cho_duyet: 'Chờ kiểm duyệt', cho_duyet_cap_2: 'Chờ duyệt cấp 2',
  dang_duyet: 'Đang ghi vào kho', da_duyet: 'Đã vào kho', tu_choi: 'Bị từ chối', loi: 'Lỗi' }

const step = ref(1), cur = ref(null)
const fi = ref(null), di = ref(null), over = ref(false), picked = ref([]), skipped = ref([]), root = ref('')
const doMat = ref(0), donVi = ref('chung'), loai = ref(''), cap = ref('goc'), tatCa = ref(false), duyet = ref(false)
const running = ref(false), batch = ref(null), errors = ref([])
const prog = reactive({ total: 0, done: 0, dup: 0, err: 0, phase: '' })
const canReview = computed(() => has('reviewer', 'admin'))
// kho Mật (1.6.0): chỉ độ mật ≥ 1; các danh mục khác: tài liệu thường (tài liệu Mật nạp tại kho Mật – lưu riêng)
const levels = computed(() => cur.value?.mat ? [...Array(auth.user.effective_clearance + 1).keys()].filter((i) => i >= 1) : [0])
const exts = computed(() => (cur.value?.luu_tru ? (tatCa.value ? [...EXT_DOC, ...EXT_MORE] : EXT_DOC)
  : root.value && !tatCa.value ? ['.docx', '.doc', '.pdf'] : EXT_ALL))
const accept = computed(() => exts.value.join(','))
const extText = computed(() => 'Định dạng nạp: ' + exts.value.map((x) => x.slice(1).toUpperCase()).join(', '))

function choose(c) {
  cur.value = c
  reset()
  loai.value = Object.keys(c.loai_chon || {})[0] || ''
  doMat.value = levels.value[0] ?? 0
  donVi.value = c.mat && auth.user.phong_ban ? auth.user.phong_ban : 'chung'  // tài liệu Mật: mặc định phạm vi phòng ban
  step.value = 2
}
watch(() => props.start, (id) => { const c = props.cats.find((x) => x.id === id); if (c && !running.value) choose(c) }, { immediate: true })
watch(tatCa, () => { if (picked.value.length || skipped.value.length) classify(picked.value.concat(skipped.value.map(({ ly_do, ...x }) => x))) })  // eslint-disable-line no-unused-vars

function reset() { picked.value = []; skipped.value = []; root.value = ''; errors.value = []; batch.value = null; Object.assign(prog, { total: 0, done: 0, dup: 0, err: 0, phase: '' }) }
function again() { reset(); step.value = cur.value ? 2 : 1 }
function onPick(e) { const list = [...e.target.files].map((f) => ({ file: f, path: f.webkitRelativePath || f.name })); e.target.value = ''; take(list) }

// Kéo thả: đọc cả cây thư mục (FileSystem API của trình duyệt)
async function onDrop(e) {
  over.value = false
  if (running.value) return
  const entries = [...(e.dataTransfer?.items || [])].map((i) => i.webkitGetAsEntry?.()).filter(Boolean)
  const out = []
  const walk = async (en) => {
    if (en.isFile) { const f = await new Promise((ok, no) => en.file(ok, no)); out.push({ file: f, path: en.fullPath.replace(/^\//, '') }) }
    else if (en.isDirectory) {
      const rd = en.createReader()
      for (;;) { const part = await new Promise((ok, no) => rd.readEntries(ok, no)); if (!part.length) break; for (const x of part) await walk(x) }
    }
  }
  for (const en of entries) await walk(en)
  take(out)
}

function take(list) {
  const folder = list.some((x) => x.path.includes('/'))
  root.value = folder ? list.find((x) => x.path.includes('/')).path.split('/')[0] : ''
  classify(list)
}
function classify(list) {
  const keep = [], skip = []
  for (const it of list) {
    const parts = it.path.split('/'), name = parts[parts.length - 1]
    const ext = (name.match(/\.[^.]+$/)?.[0] || '').toLowerCase()
    if (parts.some((p) => p.startsWith('.')) || name.startsWith('~$') || name.toLowerCase() === 'thumbs.db') skip.push({ ...it, ly_do: 'tệp tạm, tệp ẩn' })
    else if (!exts.value.includes(ext)) skip.push({ ...it, ly_do: `định dạng ${ext || '(không có)'} không nạp` })
    else if (!it.file.size) skip.push({ ...it, ly_do: 'tệp rỗng' })
    else keep.push(it)
  }
  picked.value = keep; skipped.value = skip
}

/** Thư mục cấp 1 = cơ quan nhận/gửi; cấp 2 trở xuống = chủ đề (như tools.import_archive). */
function folderMeta(it) {
  let parts = it.path.split('/').slice(0, -1)
  if (root.value && parts[0] === root.value) parts = cap.value === 'co_quan' ? parts : parts.slice(1)
  return { co_quan_lien_quan: parts[0] || '', chu_de: parts.slice(1).join(' / '), thu_muc: parts.join('/'),
    ten_tep: it.file.name, ngay_sua_tep: new Date(it.file.lastModified || Date.now()).toISOString().replace(/\.\d+Z$/, 'Z') }
}

async function start() {
  const items = picked.value, c = cur.value
  if (!items.length) return
  step.value = 4
  running.value = true; errors.value = []; batch.value = null
  Object.assign(prog, { total: items.length, done: 0, dup: 0, err: 0, phase: 'Đang tải lên' })
  const nhom = c.nhom || 'tai_lieu'
  let lo = ''
  try {
    if (root.value || items.length > 1) lo = (await api.post('/ingest/batches', { ten: root.value || c.ten, nhom, duyet: duyet.value && !c.hai_cap })).id
  } catch (e) { toast(e.message, 'err'); running.value = false; step.value = 3; return }
  const dups = []
  let k = 0
  const worker = async () => {
    while (k < items.length) {
      const it = items[k++]
      const them = { ...(lo ? { lo } : {}), ...(c.luu_tru ? { ...folderMeta(it), _chi_quy_tac: true } : {}),
        ...(c.hai_cap ? { de_xuat_luong: 'B' } : {}) }
      const fd = new FormData()
      fd.append('file', it.file, it.file.name); fd.append('do_mat', doMat.value); fd.append('don_vi', donVi.value); fd.append('nhom', nhom)
      if (loai.value) fd.append('loai', loai.value)
      if (Object.keys(them).length) fd.append('them', JSON.stringify(them))
      try {
        const r = await api.upload('/ingest/jobs', fd)
        if (r.status === 'bo_qua') { prog.dup++; dups.push({ tep: it.path, ly_do: `Trùng hoàn toàn với tệp đã nạp (${r.trung})` }) }
      } catch (e) { prog.err++; errors.value.push({ tep: it.path, ly_do: e.message }) }
      prog.done++
    }
  }
  await Promise.all([worker(), worker(), worker()])  // 3 tệp song song: không dồn tải máy chủ
  if (lo) {
    try {
      await api.post(`/ingest/batches/${lo}/xong`, { bo_qua: [...skipped.value.map((x) => ({ tep: x.path, ly_do: x.ly_do })), ...dups, ...errors.value] })
      prog.phase = 'Đã tải lên – hệ thống đang chuyển đổi, trích thông tin' + (c.luu_tru ? ', đánh dấu bản nháp' : '')
      poll(lo)
    } catch (e) { toast(e.message, 'err') }
  } else prog.phase = 'Đã tải lên – hệ thống đang xử lý, sau đó chờ kiểm duyệt'
  running.value = false
  toast(`Đã tải lên ${prog.done - prog.err - prog.dup} tệp${prog.dup ? `, bỏ qua ${prog.dup} tệp trùng` : ''}.`)
  emit('done')
}

let timer = null
function poll(lo) {
  clearInterval(timer)
  const tick = async () => {
    try {
      batch.value = await api.get(`/ingest/batches/${lo}`)
      if (['xong', 'loi'].includes(batch.value.status)) { clearInterval(timer); prog.phase = 'Hệ thống đã xử lý xong lô tài liệu'; emit('done') }
    } catch { clearInterval(timer) }
  }
  tick(); timer = setInterval(tick, 4000)
}
onUnmounted(() => clearInterval(timer))
function csv() { api.download(`/ingest/batches/${batch.value.id}/csv`, `lo-nap-${batch.value.id.slice(0, 8)}.csv`).catch((e) => toast(e.message, 'err')) }
</script>

<style scoped>
.wz { border: 1px solid var(--brand) }
.wz-head h3 { margin: 0; display: flex; align-items: center; gap: .4rem }
.wz-steps { display: flex; flex-wrap: wrap; gap: .4rem 1rem; list-style: none; padding: 0; margin: .6rem 0 1rem; font-size: .88rem; color: var(--muted) }
.wz-steps li { display: flex; align-items: center; gap: .35rem }
.wz-steps li.on { color: var(--text); font-weight: 600 }
.wz-steps li.done { color: var(--ok) }
.wz-n { width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; border: 1px solid currentColor; font-size: .78rem }
.wz-steps li.on .wz-n { background: var(--brand); color: var(--on-brand); border-color: var(--brand) }
.wz-cats { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: .6rem }
.wz-cat { display: flex; gap: .6rem; align-items: flex-start; text-align: left; padding: .75rem .8rem; border: 1px solid var(--line);
  border-radius: 12px; background: var(--surface); color: var(--text); cursor: pointer }
.wz-cat > span:last-child { display: grid; gap: .2rem }
.wz-cat:hover, .wz-cat.on { border-color: var(--brand); box-shadow: 0 0 0 2px var(--brand-soft) }
.hub-ico { width: 32px; height: 32px; border-radius: 9px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); flex: none }
.wz-sum { display: flex; flex-wrap: wrap; gap: .4rem .9rem; align-items: center; margin: .7rem 0 }
.wz-sum details { flex-basis: 100% }
.wz-adv { margin-top: .6rem }
.wz-conf { width: 100% }
.wz-conf th { width: 11rem; text-align: left; color: var(--muted); font-weight: 500; vertical-align: top }
.wz-nav { margin-top: 1rem; gap: .5rem }
.up-opts { margin-top: .6rem }
.up-prog { display: grid; gap: .45rem }
.up-batch { display: flex; flex-wrap: wrap; gap: .3rem .9rem; align-items: center }
</style>
