<template>
  <!-- Nạp tài liệu vào MỘT danh mục của Kho dữ liệu (1.6.0): chọn tệp hoặc cả thư mục (trình duyệt đọc cây thư mục,
       tải lần lượt từng tệp; thư mục cấp 1 = cơ quan, cấp 2 trở xuống = chủ đề với kho văn bản tham mưu). -->
  <div class="card up">
    <div class="row up-head">
      <h3 class="grow"><Icon name="upload" :size="16" /> Nạp vào: {{ cat.ten }}</h3>
      <div class="seg narrow">
        <button :class="{ on: mode === 'tep' }" :disabled="running" @click="mode = 'tep'">Chọn tệp</button>
        <button :class="{ on: mode === 'thu_muc' }" :disabled="running" @click="mode = 'thu_muc'">Chọn thư mục</button>
      </div>
    </div>
    <p class="muted small">{{ cat.huong_dan }}</p>

    <div :class="['drop', { over }]" @click="pick" @dragover.prevent="over = true" @dragleave="over = false" @drop.prevent="onDrop">
      <Icon :name="mode === 'thu_muc' ? 'folder' : 'upload'" :size="26" />
      <p style="margin:.4rem 0 0"><b>{{ mode === 'thu_muc' ? 'Kéo thả thư mục vào đây' : 'Kéo thả tệp vào đây' }}</b> hoặc bấm để chọn</p>
      <p class="small" style="margin:.2rem 0 0">{{ extText }}</p>
      <p v-if="picked.length" class="small" style="margin:.4rem 0 0;color:var(--text)">
        {{ root ? `Thư mục “${root}”: ` : 'Đã chọn: ' }}{{ picked.length }} tệp sẽ nạp<span v-if="skipped.length"> · bỏ qua {{ skipped.length }} tệp</span></p>
    </div>
    <input ref="fi" type="file" multiple hidden :accept="accept" @change="onPick" />
    <input ref="di" type="file" multiple hidden webkitdirectory directory @change="onPick" />

    <div class="form-grid up-opts">
      <label>Độ mật <select v-model.number="doMat"><option v-for="i in levels" :key="i" :value="i">{{ DO_MAT[i] }}</option></select></label>
      <label>Phạm vi đơn vị <input v-model="donVi" placeholder="chung hoặc mã đơn vị, cách nhau dấu phẩy" /></label>
      <label v-if="cat.loai_chon">Loại tài liệu <select v-model="loai"><option v-for="(v, k) in cat.loai_chon" :key="k" :value="k">{{ v }}</option></select></label>
      <label v-if="cat.luu_tru && mode === 'thu_muc'">Thư mục đã chọn là
        <select v-model="cap"><option value="goc">Kho gốc (thư mục con cấp 1 = cơ quan)</option>
          <option value="co_quan">Thư mục của một cơ quan (tên thư mục = cơ quan)</option></select></label>
    </div>
    <div class="row up-checks">
      <label v-if="mode === 'thu_muc' || cat.luu_tru" class="small"><input v-model="tatCa" type="checkbox" /> Nạp cả PDF, ODT, RTF, MD, TXT
        <span class="muted">(mặc định chỉ {{ cat.luu_tru ? '.docx, .doc' : 'các định dạng văn bản thông dụng' }})</span></label>
      <label v-if="canReview && !cat.hai_cap" class="small"><input v-model="duyet" type="checkbox" /> Duyệt cả lô sau khi xử lý (Luồng A)</label>
    </div>
    <p v-if="cat.hai_cap" class="note small"><Icon name="scale" :size="13" /> Văn bản chuẩn được duyệt hai cấp bởi hai cán bộ khác nhau tại
      <b>Tiến trình nạp, kiểm duyệt</b>; nội dung được trích nguyên văn khi trả lời.</p>
    <p v-if="cat.luu_tru" class="muted small">Trong cùng thư mục, các tệp nội dung gần trùng là các phiên bản của một văn bản: giữ bản chính,
      còn lại đánh dấu bản nháp (không dùng làm tiền lệ). Tệp đứng riêng luôn được dùng, kể cả bản dự thảo chưa có số. Tệp đã nạp được bỏ qua.</p>

    <div class="row">
      <button class="btn" :disabled="running || !picked.length" @click="start"><Icon name="upload" :size="15" />
        {{ running ? 'Đang tải lên…' : `Nạp ${picked.length || ''} tệp` }}</button>
      <button v-if="picked.length && !running" class="btn ghost sm" @click="reset">Bỏ chọn</button>
      <span class="muted small">Độ mật tối đa hệ thống được xử lý: {{ DO_MAT[auth.user.system_max_clearance] }}. Văn bản có ký hiệu “M” trong khối Nơi nhận được tự nâng độ mật.</span>
    </div>

    <!-- Tiến trình tải lên và xử lý lô -->
    <div v-if="prog.total" class="up-prog">
      <div class="row small"><b class="grow">{{ prog.phase }}</b><span>{{ prog.done }}/{{ prog.total }} tệp
        <template v-if="prog.dup"> · {{ prog.dup }} trùng (bỏ qua)</template><template v-if="prog.err"> · {{ prog.err }} lỗi</template></span></div>
      <div class="tc-bar"><i :style="{ width: Math.round((prog.done / prog.total) * 100) + '%' }" /></div>
      <div v-if="batch" class="up-batch small">
        <span :class="['tag', BST[batch.status]?.cls]">{{ BST[batch.status]?.label || batch.status }}</span>
        <span v-for="(n, s) in batch.dem" :key="s" class="muted">{{ STATUS[s] || s }}: <b>{{ n }}</b></span>
        <span v-if="batch.stats?.ban_nhap" class="muted">Bản nháp: <b>{{ batch.stats.ban_nhap }}</b></span>
        <button class="btn ghost sm" @click="csv"><Icon name="download" :size="13" /> Báo cáo CSV</button>
      </div>
      <p v-if="batch?.error" class="err small">{{ batch.error }}</p>
      <details v-if="errors.length" class="small"><summary>{{ errors.length }} tệp lỗi tải lên</summary>
        <div v-for="e in errors" :key="e.tep">{{ e.tep }}: {{ e.ly_do }}</div></details>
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

const props = defineProps({ cat: { type: Object, required: true } })
const emit = defineEmits(['done'])
const EXT_DOC = ['.docx', '.doc']
const EXT_MORE = ['.pdf', '.odt', '.rtf', '.md', '.txt']
const EXT_ALL = ['.pdf', '.doc', '.docx', '.xlsx', '.pptx', '.html', '.htm', '.md', '.txt', '.csv', '.png', '.jpg', '.jpeg', '.tif', '.tiff']
const BST = { dang_tai: { label: 'Đang tải lên', cls: '' }, dang_xu_ly: { label: 'Đang xử lý', cls: 'b' },
  dang_duyet: { label: 'Đang duyệt cả lô', cls: 'b' }, xong: { label: 'Hoàn thành', cls: 'ok' }, loi: { label: 'Lỗi', cls: 'err' } }

const fi = ref(null), di = ref(null), over = ref(false), mode = ref('tep'), picked = ref([]), skipped = ref([]), root = ref('')
const doMat = ref(0), donVi = ref('chung'), loai = ref(''), cap = ref('goc'), tatCa = ref(false), duyet = ref(false)
const running = ref(false), batch = ref(null), errors = ref([])
const prog = reactive({ total: 0, done: 0, dup: 0, err: 0, phase: '' })
const canReview = computed(() => has('reviewer', 'admin'))
const levels = computed(() => [...Array(Math.min(auth.user.clearance, auth.user.system_max_clearance) + 1).keys()])
const exts = computed(() => (props.cat.luu_tru ? (tatCa.value ? [...EXT_DOC, ...EXT_MORE] : EXT_DOC)
  : mode.value === 'thu_muc' && !tatCa.value ? ['.docx', '.doc', '.pdf'] : EXT_ALL))
const accept = computed(() => exts.value.join(','))
const extText = computed(() => 'Định dạng: ' + exts.value.map((x) => x.slice(1).toUpperCase()).join(', '))
watch(() => props.cat, () => { reset(); loai.value = Object.keys(props.cat.loai_chon || {})[0] || ''; mode.value = props.cat.luu_tru ? 'thu_muc' : 'tep' }, { immediate: true })
watch(tatCa, () => { if (picked.value.length || skipped.value.length) classify(picked.value.concat(skipped.value.map(({ ly_do, ...x }) => x))) })  // eslint-disable-line no-unused-vars

function reset() { picked.value = []; skipped.value = []; root.value = ''; errors.value = []; batch.value = null; Object.assign(prog, { total: 0, done: 0, dup: 0, err: 0, phase: '' }) }
function pick() { if (!running.value) (mode.value === 'thu_muc' ? di : fi).value.click() }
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
      for (;;) { const batch = await new Promise((ok, no) => rd.readEntries(ok, no)); if (!batch.length) break; for (const x of batch) await walk(x) }
    }
  }
  for (const en of entries) await walk(en)
  if (entries.some((x) => x.isDirectory)) mode.value = 'thu_muc'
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
  const items = picked.value
  if (!items.length) return
  running.value = true; errors.value = []; batch.value = null
  Object.assign(prog, { total: items.length, done: 0, dup: 0, err: 0, phase: 'Đang tải lên' })
  const nhom = props.cat.nhom || 'tai_lieu'
  let lo = ''
  const isBatch = mode.value === 'thu_muc' || items.length > 1
  try {
    if (isBatch) lo = (await api.post('/ingest/batches', { ten: root.value || props.cat.ten, nhom, duyet: duyet.value && !props.cat.hai_cap })).id
  } catch (e) { toast(e.message, 'err'); running.value = false; return }
  const dups = []
  let k = 0
  const worker = async () => {
    while (k < items.length) {
      const it = items[k++]
      const them = { ...(lo ? { lo } : {}), ...(props.cat.luu_tru ? { ...folderMeta(it), _chi_quy_tac: true } : {}),
        ...(props.cat.hai_cap ? { de_xuat_luong: 'B' } : {}) }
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
      prog.phase = 'Đã tải lên – hệ thống đang chuyển đổi, trích thông tin, đánh dấu bản nháp'
      poll(lo)
    } catch (e) { toast(e.message, 'err') }
  } else prog.phase = 'Đã tải lên – đang xử lý, chờ kiểm duyệt'
  running.value = false; picked.value = []; skipped.value = []
  toast(`Đã tải lên ${prog.done - prog.err - prog.dup} tệp${prog.dup ? `, bỏ qua ${prog.dup} tệp trùng` : ''}.`)
  emit('done')
}

let timer = null
function poll(lo) {
  clearInterval(timer)
  const tick = async () => {
    try {
      batch.value = await api.get(`/ingest/batches/${lo}`)
      if (['xong', 'loi'].includes(batch.value.status)) { clearInterval(timer); prog.phase = 'Lô nạp đã xử lý xong'; emit('done') }
    } catch { clearInterval(timer) }
  }
  tick(); timer = setInterval(tick, 4000)
}
onUnmounted(() => clearInterval(timer))
function csv() { api.download(`/ingest/batches/${batch.value.id}/csv`, `lo-nap-${batch.value.id.slice(0, 8)}.csv`).catch((e) => toast(e.message, 'err')) }
</script>

<style scoped>
.up-head h3 { margin: 0; display: flex; align-items: center; gap: .4rem }
.up-opts { margin-top: .8rem }
.up-checks { flex-wrap: wrap; gap: .3rem 1.2rem; margin: .5rem 0 }
.up-prog { margin-top: .9rem; display: grid; gap: .4rem }
.up-batch { display: flex; flex-wrap: wrap; gap: .3rem .9rem; align-items: center }
</style>
