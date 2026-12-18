<template>
  <div class="page">
  <PageHeader title="Quản trị" icon="shield" desc="Tài khoản, phòng ban, vai trò và phạm vi truy cập; phản hồi người dùng, chất lượng nạp dữ liệu, kỹ năng, công cụ của tác tử." />
  <div class="tabs">
    <button v-for="t in tabs" :key="t.id" :class="{ on: tab === t.id }" @click="go(t.id)">{{ t.label }}</button>
  </div>

  <div v-if="tab !== 'tai-khoan'" class="card tip-card row">
    <Icon name="activity" :size="18" /><span class="grow">Trạng thái dịch vụ, người dùng, hiệu năng, nhật ký hệ thống và kiểm toán xem tại màn hình <b>Giám sát hệ thống</b>;
      chất lượng cơ sở tri thức tại <b>Giám định dữ liệu</b>.</span>
    <router-link to="/giam-sat" class="btn ghost sm">Giám sát</router-link><router-link to="/giam-dinh" class="btn ghost sm">Giám định</router-link>
  </div>

  <AccountsAdmin v-if="tab === 'tai-khoan'" />

  <div v-if="tab === 'cau-hinh'" class="cfg">
    <p class="muted small">Cấu hình có hiệu lực ngay khi hệ thống đang chạy (tối đa vài giây ở mọi dịch vụ); mọi thay đổi ghi nhật ký kiểm toán.</p>
    <div v-for="g in cfgGroups" :key="g.ten" class="card cfg-card">
      <h3>{{ g.ten }}</h3>
      <div v-for="s in g.items" :key="s.khoa" class="cfg-row">
        <div class="grow">
          <div class="cfg-t"><b>{{ s.ten || s.khoa }}</b>
            <span :class="['tag', s.gia_tri ? 'ok' : '']">{{ s.gia_tri ? 'Đang bật' : 'Đang tắt' }}</span></div>
          <p class="muted small">{{ s.mo_ta }}</p>
          <p v-if="s.nguoi_sua" class="faint small">Sửa lần cuối: {{ s.nguoi_sua }} · {{ fmtDate(s.updated_at) }}</p>
        </div>
        <label class="cfg-sw" :title="s.gia_tri ? 'Tắt' : 'Bật'">
          <input type="checkbox" :checked="s.gia_tri" :disabled="cfgBusy" @change="toggleCfg(s, $event)" /><i /></label>
      </div>
    </div>
  </div>

  <div v-if="tab === 'phan-hoi'" class="card">
    <div class="row"><h3 class="grow">Phản hồi của người dùng (vòng cải tiến “mỗi lỗi chỉ xảy ra một lần”)</h3>
      <select v-model="fbStatus" @change="loadFb"><option value="moi">Chưa xử lý</option><option value="da_xu_ly">Đã xử lý</option></select></div>
    <table>
      <tr><th>Câu hỏi</th><th>Câu trả lời</th><th>Phản hồi</th><th></th></tr>
      <tr v-for="f in feedback" :key="f.id">
        <td>{{ f.question }}<br><span class="muted">{{ f.username }} · {{ fmtDate(f.created_at) }} · {{ f.route }}</span></td>
        <td><div class="md" style="max-height:160px;overflow:auto" v-html="render(f.answer)" /></td>
        <td :class="f.rating < 0 ? 'err' : 'ok'">{{ f.rating < 0 ? 'Sai' : 'Đúng' }}<br>{{ f.comment }}<div class="muted">{{ f.resolution }}</div></td>
        <td><button v-if="f.status === 'moi'" class="btn ghost sm" @click="resolve(f)">Ghi nhận xử lý</button></td>
      </tr>
    </table>
    <p class="muted" style="font-size:.85rem">Quy trình: xác định nguyên nhân (dữ liệu / truy xuất / ngữ cảnh / mô hình) → sửa ở tầng tương ứng
      (bổ sung tài liệu, sửa kỹ năng, thuật ngữ, ngưỡng) → bổ sung ca kiểm thử vào bộ golden set.</p>
  </div>

  <div v-if="tab === 'chat-luong'" class="card">
    <div class="md" v-html="render(quality.markdown || '')" />
    <h3>Tài liệu chất lượng thấp</h3>
    <table><tr v-for="x in quality.low_quality || []" :key="x.id"><td><router-link :to="'/kiem-duyet/' + x.id">{{ x.filename }}</router-link></td>
      <td>{{ x.diem }}</td><td class="muted">{{ x.canh_bao.join(' · ') }}</td></tr></table>
  </div>

  <div v-if="tab === 'ky-nang'" class="card">
    <p class="muted">Kỹ năng, chỉ thị, thuật ngữ là các tệp Markdown trong thư mục skills/, prompts/, glossary/ (quản lý phiên bản bằng Git).
      Mọi thay đổi phải chạy bộ kiểm thử hồi quy trước khi áp dụng.</p>
    <div v-for="s in skills" :key="s.name" class="src"><b>{{ s.name }}</b> – {{ s.description }}
      <details><summary>Nội dung</summary><div class="md" v-html="render(s.body)" /></details></div>
    <h3>Công cụ của tác tử (MCP: /api/chat/mcp/)</h3>
    <table><tr v-for="t in tools" :key="t.name"><td><code>{{ t.name }}</code></td><td>{{ t.description }}</td><td>{{ t.writes ? 'ghi' : 'chỉ đọc' }}</td></tr></table>
  </div>

</div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api'
import { can } from '../auth'
import AccountsAdmin from '../components/AccountsAdmin.vue'
import { render, fmtDate } from '../md'
import { confirmBox, promptBox, toast } from '../ui'
import Icon from '../components/Icon.vue'
import PageHeader from '../components/PageHeader.vue'

const tabs = [
  ...(can('tai_khoan') ? [{ id: 'tai-khoan', label: 'Tài khoản, phân quyền' }] : []),
  ...(can('quan_tri') ? [{ id: 'cau-hinh', label: 'Cấu hình hệ thống' }, { id: 'phan-hoi', label: 'Phản hồi' },
    { id: 'chat-luong', label: 'Chất lượng nạp dữ liệu' }, { id: 'ky-nang', label: 'Kỹ năng, bộ tiêu chí, công cụ' }] : [])]
const route = useRoute()
const tab = ref(tabs.find((t) => t.id === route.query.tab)?.id || tabs[0]?.id || '')
const feedback = ref([]), fbStatus = ref('moi'), quality = ref({}), skills = ref([]), tools = ref([])
const settings = ref([]), cfgBusy = ref(false)
const cfgGroups = computed(() => Object.values(settings.value.reduce((acc, s) => {
  const g = s.nhom || 'Chung'; (acc[g] ||= { ten: g, items: [] }).items.push(s); return acc
}, {})))

onMounted(() => { if (tab.value) go(tab.value) })
async function toggleCfg(s, ev) {
  const val = ev.target.checked
  const msg = s.khoa === 'duyet_2_buoc' && !val
    ? 'Tắt duyệt hai bước: văn bản chuẩn chỉ cần một cán bộ kiểm duyệt duyệt một lần là ghi vào kho. Tiếp tục?'
    : `${val ? 'Bật' : 'Tắt'} “${s.ten || s.khoa}”?`
  if (!(await confirmBox(msg, { ok: val ? 'Bật' : 'Tắt', danger: !val }))) { ev.target.checked = !val; return }
  cfgBusy.value = true
  try { settings.value = await api.put('/admin/cai-dat', { khoa: s.khoa, gia_tri: val }); toast(`Đã ${val ? 'bật' : 'tắt'} “${s.ten || s.khoa}”.`) }
  catch (e) { ev.target.checked = !val; toast(e.message, 'err') } finally { cfgBusy.value = false }
}
async function go(t) {
  tab.value = t
  if (t === 'cau-hinh') settings.value = await api.get('/admin/cai-dat').catch((e) => { toast(e.message, 'err'); return [] })
  if (t === 'phan-hoi') loadFb()
  if (t === 'chat-luong') quality.value = await api.get('/ingest/reports/quality')
  if (t === 'ky-nang') { skills.value = await api.get('/chat/skills'); tools.value = await api.get('/chat/tools') }
}
async function loadFb() { feedback.value = await api.get('/chat/feedback', { status: fbStatus.value }) }
async function resolve(f) {
  const resolution = await promptBox('Ghi nhận xử lý phản hồi', { message: f.question, placeholder: 'Nguyên nhân (dữ liệu / truy xuất / ngữ cảnh / mô hình) và biện pháp đã thực hiện…', ok: 'Lưu' })
  if (resolution) { await api.post(`/chat/feedback/${f.id}/resolve`, { resolution }); loadFb() }
}
</script>

<style scoped>
.cfg-card h3 { font-size: 1rem; margin-bottom: .3rem }
.cfg-row { display: flex; align-items: center; gap: 1.2rem; padding: .8rem 0; border-top: 1px solid var(--line) }
.cfg-row:first-of-type { border-top: 0 }
.cfg-t { display: flex; align-items: center; gap: .5rem } .cfg-row p { margin: .25rem 0 0 }
.faint { color: var(--faint) }
.cfg-sw { position: relative; flex: none; cursor: pointer }
.cfg-sw input { position: absolute; opacity: 0; inset: 0; margin: 0; cursor: pointer }
.cfg-sw i { display: block; width: 46px; height: 26px; border-radius: 99px; background: var(--line-2); position: relative; transition: background .15s }
.cfg-sw i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 20px; height: 20px; border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(0, 0, 0, .25); transition: transform .15s }
.cfg-sw input:checked + i { background: var(--brand) } .cfg-sw input:checked + i::after { transform: translateX(20px) }
.cfg-sw input:focus-visible + i { outline: 2px solid var(--brand); outline-offset: 2px }
.cfg-sw input:disabled + i { opacity: .5 }
</style>
