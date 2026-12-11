<template>
  <!-- Kho dữ liệu (1.6.0): gom Nạp dữ liệu, Danh mục tài liệu, Kho văn bản tham mưu, Văn bản chuẩn vào một tiện ích.
       Mỗi danh mục: nạp tài liệu (tệp hoặc cả thư mục) ngay tại danh mục đó + danh sách tài liệu của danh mục. -->
  <div class="page">
    <PageHeader title="Kho dữ liệu" icon="database"
                desc="Nạp và tra cứu tài liệu theo từng danh mục. Tài liệu chỉ được dùng để trả lời sau khi kiểm duyệt." />

    <div class="hub-tabs">
      <button v-for="c in CATS" :key="c.id" :class="['hub-tab', { on: tab === c.id }]" @click="go(c.id)">
        <span class="hub-ico"><Icon :name="c.icon" :size="18" /></span>
        <span><b>{{ c.ten }}</b><span class="muted small">{{ c.mo_ta }}</span></span>
      </button>
    </div>

    <template v-if="cat.nap">
      <button v-if="!showUp" class="btn sm" style="margin-bottom:.8rem" @click="showUp = true"><Icon name="upload" :size="14" /> Nạp tài liệu vào danh mục này</button>
      <UploadPanel v-else :cat="cat" @done="bump++" />
    </template>

    <KnowledgeView v-if="tab === 'tham-muu'" :key="'tm' + bump" embedded />
    <ExactView v-else-if="tab === 'chuan'" :key="'c' + bump" embedded />
    <DocumentsView v-else-if="tab === 'ky-thuat'" :key="'kt' + bump" embedded loai-co="su_co,huong_dan,tai_lieu_ky_thuat" />
    <DocumentsView v-else-if="tab === 'tham-khao'" :key="'tk' + bump" embedded nhom="khac" />
    <template v-else-if="tab === 'xu-ly'">
      <div v-if="batches.length" class="card">
        <h3>Lô nạp cả thư mục</h3>
        <table><tr><th>Thư mục</th><th>Trạng thái</th><th>Số tệp</th><th>Kết quả</th><th></th></tr>
          <tr v-for="b in batches" :key="b.id">
            <td><b>{{ b.ten || b.id.slice(0, 8) }}</b><br><span class="muted small">{{ b.uploader }} · {{ fmtDate(b.created_at) }}</span></td>
            <td><span :class="['tag', b.status === 'xong' ? 'ok' : b.status === 'loi' ? 'err' : 'b']">{{ BST[b.status] || b.status }}</span></td>
            <td>{{ b.so_tep }}<span v-if="b.bo_qua?.length" class="muted small"> (bỏ qua {{ b.bo_qua.length }})</span></td>
            <td class="small"><span v-for="(n, s) in b.dem" :key="s">{{ STATUS[s] || s }}: <b>{{ n }}</b>&nbsp; </span>
              <span v-if="b.stats?.ban_nhap">Bản nháp: <b>{{ b.stats.ban_nhap }}</b></span></td>
            <td><button class="btn ghost sm" @click="csv(b)"><Icon name="download" :size="13" /> CSV</button></td>
          </tr></table>
      </div>
      <IngestView :key="'x' + bump" embedded />
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { STATUS, fmtDate } from '../md'
import { toast } from '../ui'
import Icon from '../components/Icon.vue'
import PageHeader from '../components/PageHeader.vue'
import UploadPanel from '../components/UploadPanel.vue'
import DocumentsView from './DocumentsView.vue'
import ExactView from './ExactView.vue'
import IngestView from './IngestView.vue'
import KnowledgeView from './KnowledgeView.vue'

// Danh mục. luu_tru: kho văn bản tham mưu – nạp theo cây thư mục cơ quan/chủ đề, đánh dấu bản nháp, trích thẻ tri thức.
const CATS = [
  { id: 'tham-muu', icon: 'book', ten: 'Kho văn bản tham mưu', mo_ta: 'Văn bản đơn vị đã ban hành: tiền lệ, văn phong',
    nap: true, nhom: 'van_ban_di', luu_tru: true,
    huong_dan: 'Chọn thư mục kho (cấp 1 là cơ quan nhận/gửi, cấp 2 là chủ đề). Hệ thống nạp các tệp .docx, .doc, trích số, ký hiệu, trích yếu, Kính gửi, Nơi nhận, người ký; sau đó trích thẻ tri thức khi rảnh.' },
  { id: 'chuan', icon: 'scale', ten: 'Văn bản chuẩn', mo_ta: 'Luật, nghị định, quy định: trích nguyên văn',
    nap: true, nhom: 'tai_lieu', hai_cap: true,
    huong_dan: 'Văn bản quy phạm, quy định, quyết định của đơn vị cần trích NGUYÊN VĂN điều, khoản khi trả lời. Mỗi văn bản phải có số hiệu, tên; duyệt hai cấp.' },
  { id: 'ky-thuat', icon: 'wrench', ten: 'Tài liệu kỹ thuật', mo_ta: 'Hướng dẫn, sự cố: dùng cho Hỗ trợ kỹ thuật',
    nap: true, nhom: 'tai_lieu', loai_chon: { huong_dan: 'Hướng dẫn sử dụng, xử lý', su_co: 'Sự cố đã xử lý', tai_lieu_ky_thuat: 'Tài liệu kỹ thuật' },
    huong_dan: 'Hướng dẫn cài đặt, sử dụng, xử lý sự cố thiết bị, phần mềm. Trợ lý Hỗ trợ kỹ thuật ưu tiên tìm trong danh mục này.' },
  { id: 'tham-khao', icon: 'folder', ten: 'Tài liệu tham khảo', mo_ta: 'Báo cáo, kế hoạch, tài liệu nội bộ khác',
    nap: true, nhom: 'tai_lieu',
    huong_dan: 'Báo cáo, kế hoạch, công văn đến, tài liệu nội bộ dùng để tra cứu, trả lời có dẫn nguồn.' },
  { id: 'xu-ly', icon: 'activity', ten: 'Tiến trình nạp, kiểm duyệt', mo_ta: 'Chuyển đổi, chất lượng, duyệt từng tài liệu', nap: false },
]
const BST = { dang_tai: 'Đang tải lên', dang_xu_ly: 'Đang xử lý', dang_duyet: 'Đang duyệt cả lô', xong: 'Hoàn thành', loi: 'Lỗi' }
const route = useRoute(), router = useRouter()
const tab = ref(CATS.some((c) => c.id === route.query.tab) ? String(route.query.tab) : 'tham-muu')
const cat = computed(() => CATS.find((c) => c.id === tab.value))
const showUp = ref(false), bump = ref(0), batches = ref([])

function go(id) { tab.value = id; showUp.value = false; router.replace({ query: { tab: id } }) }
watch(() => route.query.tab, (t) => { if (t && t !== tab.value && CATS.some((c) => c.id === t)) tab.value = String(t) })
async function loadBatches() { try { batches.value = await api.get('/ingest/batches') } catch { batches.value = [] } }
watch([tab, bump], () => { if (tab.value === 'xu-ly') loadBatches() })
onMounted(() => { if (tab.value === 'xu-ly') loadBatches() })
function csv(b) { api.download(`/ingest/batches/${b.id}/csv`, `lo-nap-${b.id.slice(0, 8)}.csv`).catch((e) => toast(e.message, 'err')) }
</script>

<style scoped>
.hub-tabs { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: .6rem; margin-bottom: 1rem }
.hub-tab { display: flex; gap: .6rem; align-items: flex-start; text-align: left; padding: .7rem .8rem; border: 1px solid var(--line);
  border-radius: 12px; background: var(--surface); color: var(--text); cursor: pointer }
.hub-tab > span:last-child { display: grid; gap: .15rem }
.hub-tab.on { border-color: var(--brand); box-shadow: 0 0 0 2px var(--brand-soft) }
.hub-ico { width: 32px; height: 32px; border-radius: 9px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); flex: none }
</style>
