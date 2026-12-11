<template>
  <!-- Kho văn bản tham mưu (1.5.0): thẻ tri thức từng văn bản đã ban hành (quan điểm, kiến nghị của đơn vị kèm câu trích
       nguyên văn) và bộ văn phong theo loại văn bản. Cán bộ kiểm duyệt sửa thẻ, loại văn bản khỏi tiền lệ. -->
  <div :class="{ page: !embedded }">
    <PageHeader v-if="!embedded" title="Kho văn bản tham mưu" icon="book"
                desc="Đơn vị đã xử lý vấn đề gì, nêu quan điểm, kiến nghị gì – dùng làm tiền lệ khi phân tích, tham gia ý kiến, soạn thảo.">
      <button v-if="isReviewer" class="btn sm" :disabled="busy" @click="runNow"><Icon name="play" :size="14" /> Trích thẻ ngay</button>
    </PageHeader>
    <div v-else-if="isReviewer" class="row" style="margin-bottom:.6rem"><span class="grow" />
      <button class="btn sm" :disabled="busy" @click="runNow"><Icon name="play" :size="14" /> Trích thẻ ngay</button></div>

    <div v-if="isReviewer && stats" class="kpis">
      <Kpi label="Thẻ đã trích" :value="stats.trang_thai.xong || 0" icon="check" :sub="`Đang chờ: ${stats.trang_thai.cho || 0}`" />
      <Kpi label="Bản nháp (bỏ qua)" :value="stats.trang_thai.bo_qua || 0" icon="file" sub="Phiên bản khác của cùng văn bản" />
      <Kpi label="Lỗi trích" :value="stats.trang_thai.loi || 0" icon="alert" :state="stats.trang_thai.loi ? 'bad' : ''" sub="Bấm “Trích lại” trên thẻ" />
      <Kpi label="Lịch chạy nền" :value="stats.lich.interval_min ? `${stats.lich.interval_min} phút` : 'Thủ công'" icon="refresh"
           :sub="`Mỗi lượt tối đa ${stats.lich.batch} văn bản, khi hệ thống rảnh`" />
    </div>

    <div class="seg narrow" style="margin-bottom:.8rem">
      <button :class="{ on: tab === 'the' }" @click="tab = 'the'">Thẻ tri thức <span class="seg-n">{{ total }}</span></button>
      <button :class="{ on: tab === 'vp' }" @click="tab = 'vp'; loadStyle()">Bộ văn phong</button>
    </div>

    <!-- ===================== Thẻ tri thức ===================== -->
    <div v-if="tab === 'the'" class="cols kb-cols">
      <div>
        <div class="toolbar">
          <input v-model="f.q" class="field" placeholder="Tìm theo trích yếu, số hiệu, tóm tắt…" @keyup.enter="load" />
          <select v-model="f.co_quan" @change="f.chu_de = ''; load()"><option value="">Mọi cơ quan</option>
            <option v-for="x in facets.co_quan" :key="x" :value="x">{{ x }}</option></select>
          <select v-model="f.chu_de" @change="load"><option value="">Mọi chủ đề</option>
            <option v-for="x in facets.chu_de" :key="x" :value="x">{{ x }}</option></select>
          <select v-model="f.loai" @change="load"><option value="">Mọi loại</option>
            <option v-for="x in facets.loai" :key="x" :value="x">{{ LOAI[x] || x }}</option></select>
          <select v-model="f.status" @change="load"><option value="">Mọi trạng thái</option>
            <option v-for="(v, k) in ST" :key="k" :value="k">{{ v.label }}</option></select>
        </div>
        <div v-for="c in items" :key="c.doc_id" :class="['kb-item', { on: cur?.doc_id === c.doc_id, off: c.khong_dung || c.ban_nhap }]" @click="open(c)">
          <div class="row">
            <span :class="['tag', ST[c.status]?.cls]">{{ ST[c.status]?.label || c.status }}</span>
            <span v-if="c.khong_dung" class="tag err">Không dùng làm tiền lệ</span>
            <span v-if="c.do_mat" class="tag b"><Icon name="lock" :size="11" /> {{ DO_MAT[c.do_mat] }}</span>
            <span class="grow" /><span class="muted small">{{ c.ngay_ban_hanh }}</span>
          </div>
          <b class="kb-title">{{ name(c) }}</b>
          <div class="muted small">{{ [c.co_quan_lien_quan, c.chu_de].filter(Boolean).join(' › ') }}</div>
          <div v-if="c.status === 'xong'" class="muted small">{{ c.so_quan_diem }} quan điểm · {{ c.so_kien_nghi }} kiến nghị</div>
          <div v-else-if="c.reason" class="muted small">{{ c.reason }}</div>
        </div>
        <p v-if="!items.length" class="empty">{{ loaded ? 'Chưa có văn bản phù hợp. Nạp kho tại Kho dữ liệu › Kho văn bản tham mưu (chọn cả thư mục).' : 'Đang tải…' }}</p>
        <p v-if="total > items.length" class="muted small">Hiển thị {{ items.length }}/{{ total }} – thu hẹp bộ lọc để xem văn bản khác.</p>
      </div>

      <!-- Chi tiết thẻ -->
      <div>
        <div v-if="!cur" class="card empty">Chọn một văn bản để xem thẻ tri thức.</div>
        <div v-else class="card kb-detail">
          <div class="row">
            <h3 class="grow">{{ name(cur) }}</h3>
            <button class="icon-btn" title="Đóng" @click="cur = null"><Icon name="x" /></button>
          </div>
          <div class="muted small">
            {{ LOAI[cur.loai] || cur.loai }}<template v-if="cur.kinh_gui?.length"> · gửi {{ cur.kinh_gui.join('; ') }}</template>
            <template v-if="cur.nguoi_ky"> · người ký {{ cur.nguoi_ky }}</template>
          </div>
          <div class="muted small"><Icon name="folder" :size="12" /> {{ [cur.thu_muc, cur.ten_tep].filter(Boolean).join(' / ') || cur.doc_id }}
            · <router-link :to="cur.link || '/tai-lieu?xem=' + cur.doc_id">Xem toàn văn</router-link></div>
          <p v-if="cur.reason" class="muted small"><Icon name="info" :size="12" /> {{ cur.reason }}</p>

          <!-- Xem -->
          <template v-if="!editing">
            <p v-if="cur.tom_tat">{{ cur.tom_tat }}</p>
            <div v-if="cur.van_de?.length" class="kb-tags"><span v-for="v in cur.van_de" :key="v" class="tag">{{ v }}</span></div>
            <template v-for="grp in GROUPS" :key="grp.id">
              <h4>{{ grp.ten }} <span class="seg-n">{{ cur[grp.id]?.length || 0 }}</span></h4>
              <div v-for="(x, i) in cur[grp.id] || []" :key="i" class="kb-y">
                <div>{{ x.y }}</div>
                <blockquote v-if="x.trich" :class="{ unv: !x.kiem_chung }">“{{ x.trich }}”</blockquote>
                <span v-if="x.kiem_chung" class="tag ok"><Icon name="check" :size="11" /> Nguyên văn đã đối chiếu</span>
                <span v-else class="tag" title="Câu trích không tìm thấy nguyên văn trong văn bản – cán bộ cần kiểm tra">Chưa kiểm chứng</span>
              </div>
              <p v-if="!cur[grp.id]?.length" class="muted small">Không có.</p>
            </template>
            <div v-if="cur.can_cu?.length" class="muted small"><Icon name="scale" :size="12" /> Căn cứ đã viện dẫn: {{ cur.can_cu.join('; ') }}</div>
            <div v-if="cur.edited_by" class="muted small"><Icon name="edit" :size="12" /> Cán bộ đã sửa: {{ cur.edited_by }}</div>
            <div v-if="isReviewer && !cur.ban_nhap" class="row f-actions">
              <button class="btn sm" @click="startEdit"><Icon name="edit" :size="14" /> Sửa thẻ</button>
              <button class="btn ghost sm" @click="toggleUse">{{ cur.khong_dung ? 'Dùng lại làm tiền lệ' : 'Không dùng làm tiền lệ' }}</button>
              <button class="btn ghost sm" @click="redo"><Icon name="refresh" :size="14" /> Trích lại</button>
            </div>
          </template>

          <!-- Sửa -->
          <template v-else>
            <label class="kb-lbl">Tóm tắt<textarea v-model="ed.tom_tat" rows="2" class="field" /></label>
            <label class="kb-lbl">Vấn đề (mỗi dòng một vấn đề)<textarea v-model="ed.van_de" rows="3" class="field" /></label>
            <template v-for="grp in GROUPS" :key="grp.id">
              <h4>{{ grp.ten }}</h4>
              <div v-for="(x, i) in ed[grp.id]" :key="i" class="kb-y edit">
                <textarea v-model="x.y" rows="2" class="field" placeholder="Ý (viết khái quát, dùng được cho trường hợp tương tự)" />
                <textarea v-model="x.trich" rows="2" class="field" placeholder="Câu trích nguyên văn trong văn bản (để đối chiếu)" />
                <button class="icon-btn xs" title="Bỏ ý này" @click="ed[grp.id].splice(i, 1)"><Icon name="trash" :size="14" /></button>
              </div>
              <button class="btn ghost sm" @click="ed[grp.id].push({ y: '', trich: '' })"><Icon name="plus" :size="14" /> Thêm</button>
            </template>
            <p class="muted small">Câu trích được chương trình đối chiếu với nguyên văn văn bản khi lưu; câu không khớp vẫn giữ nhưng ghi “chưa kiểm chứng”.</p>
            <div class="row f-actions">
              <button class="btn sm" :disabled="busy" @click="save"><Icon name="check" :size="14" /> Lưu thẻ</button>
              <button class="btn ghost sm" @click="editing = false">Hủy</button>
            </div>
          </template>
        </div>
      </div>
    </div>

    <!-- ===================== Bộ văn phong ===================== -->
    <div v-if="tab === 'vp'">
      <div class="toolbar">
        <div class="seg narrow"><button v-for="s in styles" :key="s.loai" :class="{ on: vpLoai === s.loai }" @click="vpLoai = s.loai">
          {{ LOAI[s.loai] || s.loai }} <span class="seg-n">{{ s.so_van_ban }}</span></button></div>
        <span class="grow" />
        <button v-if="isReviewer" class="btn ghost sm" @click="rebuild"><Icon name="refresh" :size="14" /> Thống kê lại</button>
      </div>
      <p class="muted small">Mẫu câu đơn vị hay dùng, thống kê từ văn bản đã có thẻ tri thức; dấu “…” là chỗ điền thông tin của văn bản đang soạn.
        Các mẫu không bị ẩn được đưa vào chỉ thị khi soạn thảo, tham gia ý kiến.</p>
      <p v-if="!styles.length" class="empty">Chưa có bộ văn phong – cần trích thẻ tri thức cho kho văn bản trước.</p>
      <div v-if="vp" class="card">
        <template v-for="(ten, g) in vpGroups" :key="g">
          <h4>{{ ten }}</h4>
          <div v-for="(e, i) in vp.data[g] || []" :key="i" :class="['vp-row', { off: e.an }]">
            <label v-if="isReviewer" class="row small" :title="e.an ? 'Đang ẩn – không đưa vào chỉ thị' : 'Đang dùng'">
              <input type="checkbox" :checked="!e.an" @change="e.an = !$event.target.checked; dirty = true" /></label>
            <div class="grow"><div>{{ e.mau }}</div>
              <div class="muted small">{{ e.so_lan }} lần · ví dụ<template v-if="e.nguon"> ({{ e.nguon }})</template>: {{ e.vi_du }}</div></div>
          </div>
          <p v-if="!(vp.data[g] || []).length" class="muted small">Chưa có mẫu.</p>
        </template>
        <template v-if="isReviewer">
          <label class="kb-lbl">Ghi chú của cán bộ<textarea v-model="vp.ghi_chu" rows="2" class="field" @input="dirty = true" /></label>
          <button class="btn sm" :disabled="!dirty" @click="saveStyle"><Icon name="check" :size="14" /> Lưu</button>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
// embedded: hiển thị trong một thẻ của Kho dữ liệu (1.6.0), không có tiêu đề trang
defineProps({ embedded: Boolean })
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../api'
import { has } from '../auth'
import { DO_MAT, LOAI } from '../md'
import { toast } from '../ui'
import Kpi from '../components/charts/Kpi.vue'
import Icon from '../components/Icon.vue'
import PageHeader from '../components/PageHeader.vue'

const ST = { xong: { label: 'Đã trích', cls: 'ok' }, cho: { label: 'Chờ trích', cls: '' }, loi: { label: 'Lỗi', cls: 'err' },
  bo_qua: { label: 'Bỏ qua', cls: '' } }
const GROUPS = [{ id: 'quan_diem', ten: 'Quan điểm, ý kiến' }, { id: 'kien_nghi', ten: 'Đề xuất, kiến nghị' }]
const isReviewer = computed(() => has('reviewer', 'admin'))
const tab = ref('the'), items = ref([]), total = ref(0), facets = ref({ co_quan: [], chu_de: [], loai: [] }), loaded = ref(false)
const f = reactive({ q: '', co_quan: '', chu_de: '', loai: '', status: '' })
const cur = ref(null), editing = ref(false), busy = ref(false), stats = ref(null)
const ed = reactive({ tom_tat: '', van_de: '', quan_diem: [], kien_nghi: [] })
const styles = ref([]), vpGroups = ref({}), vpLoai = ref(''), dirty = ref(false)
const vp = computed(() => styles.value.find((s) => s.loai === vpLoai.value))

// Văn bản chưa có số (tệp dự thảo trong kho): dẫn theo trích yếu
const name = (c) => (c.so_hieu ? `${LOAI[c.loai] || 'Văn bản'} số ${c.so_hieu}` : '') + (c.so_hieu && c.title ? ' – ' : '')
  + (c.title ? (/^\s*(v\/v|về việc)\b/i.test(c.title) ? c.title : (c.so_hieu ? c.title : `V/v ${c.title}`)) : c.doc_id)

async function load() {
  const r = await api.get('/agent/cards', { ...f, limit: 200 })
  items.value = r.items; total.value = r.total; facets.value = r.facets; loaded.value = true
}
async function loadStats() { if (isReviewer.value) stats.value = await api.get('/agent/cards/stats') }
async function open(c) { cur.value = await api.get(`/agent/cards/${encodeURIComponent(c.doc_id)}`); editing.value = false }
function startEdit() {
  Object.assign(ed, { tom_tat: cur.value.tom_tat || '', van_de: (cur.value.van_de || []).join('\n'),
    quan_diem: (cur.value.quan_diem || []).map((x) => ({ y: x.y, trich: x.trich || '' })),
    kien_nghi: (cur.value.kien_nghi || []).map((x) => ({ y: x.y, trich: x.trich || '' })) })
  editing.value = true
}
async function save() {
  busy.value = true
  try {
    const clean = (a) => a.filter((x) => x.y.trim().length >= 3).map((x) => ({ y: x.y.trim(), trich: x.trich.trim() }))
    cur.value = await api.put(`/agent/cards/${encodeURIComponent(cur.value.doc_id)}`, { tom_tat: ed.tom_tat,
      van_de: ed.van_de.split('\n').map((x) => x.trim()).filter(Boolean), quan_diem: clean(ed.quan_diem), kien_nghi: clean(ed.kien_nghi) })
    editing.value = false; toast('Đã lưu thẻ tri thức.'); load()
  } catch (e) { toast(e.message, 'err') } finally { busy.value = false }
}
async function toggleUse() {
  cur.value = await api.put(`/agent/cards/${encodeURIComponent(cur.value.doc_id)}`, { khong_dung: !cur.value.khong_dung })
  toast(cur.value.khong_dung ? 'Văn bản không còn được dùng làm tiền lệ.' : 'Văn bản được dùng lại làm tiền lệ.'); load()
}
async function redo() {
  await api.post(`/agent/cards/${encodeURIComponent(cur.value.doc_id)}/redo`)
  toast('Thẻ sẽ được trích lại ở lượt chạy nền tới.'); open(cur.value); load(); loadStats()
}
async function runNow() {
  busy.value = true
  try { await api.post('/agent/cards/run'); toast('Đã gửi lượt trích thẻ – chạy nền khi hệ thống rảnh.') } catch (e) { toast(e.message, 'err') } finally { busy.value = false }
}
async function loadStyle() {
  const r = await api.get('/agent/style')
  vpGroups.value = r.nhom; styles.value = r.items.sort((a, b) => b.so_van_ban - a.so_van_ban); dirty.value = false
  if (!styles.value.some((s) => s.loai === vpLoai.value)) vpLoai.value = styles.value[0]?.loai || ''
}
async function saveStyle() {
  const an = Object.fromEntries(Object.entries(vp.value.data).map(([g, es]) => [g, es.map((e, i) => (e.an ? i : -1)).filter((i) => i >= 0)]))
  await api.put(`/agent/style/${vp.value.loai}`, { ghi_chu: vp.value.ghi_chu || '', an })
  dirty.value = false; toast('Đã lưu bộ văn phong.')
}
async function rebuild() { await api.post('/agent/style/rebuild'); await loadStyle(); toast('Đã thống kê lại bộ văn phong.') }

onMounted(() => { load(); loadStats() })
</script>

<style scoped>
.kb-cols { grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr); align-items: start }
.kb-item { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-sm); padding: .6rem .8rem; margin-top: .5rem; cursor: pointer }
.kb-item:hover { border-color: var(--line-2) } .kb-item.on { border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft) }
.kb-item.off { opacity: .6 }
.kb-title { display: block; margin: .25rem 0 .1rem; font-size: .92rem }
.kb-detail { position: sticky; top: 1rem }
.kb-detail h4 { margin: 1rem 0 .4rem }
.kb-tags { margin: .4rem 0 }
.kb-y { border-left: 3px solid var(--line-2); padding: .3rem .6rem; margin: .4rem 0 }
.kb-y.edit { display: grid; grid-template-columns: 1fr 1fr auto; gap: .4rem; border: 0; padding: 0 }
.kb-y blockquote { margin: .3rem 0; padding: .2rem .6rem; border-left: 3px solid var(--gold-line); color: var(--muted); font-size: .88rem }
.kb-y blockquote.unv { border-left-color: var(--line); font-style: italic }
.kb-lbl { display: block; margin: .6rem 0; font-weight: 600 }
.vp-row { display: flex; gap: .6rem; align-items: flex-start; padding: .35rem 0; border-bottom: 1px dashed var(--line) }
.vp-row.off { opacity: .5 }
.f-actions { margin-top: .8rem; gap: .5rem; flex-wrap: wrap }
@media (max-width: 900px) { .kb-cols { grid-template-columns: 1fr } .kb-y.edit { grid-template-columns: 1fr } }
</style>
