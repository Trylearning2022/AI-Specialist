<template>
  <div class="page">
    <PageHeader :title="meta.title" :icon="meta.icon" :desc="meta.desc">
      <router-link to="/tac-vu" class="btn ghost sm"><Icon name="tasks" :size="14" /> Tác vụ của tôi</router-link>
    </PageHeader>

    <div class="newtask">
      <div class="card">
        <!-- ===================== Tóm tắt / Phân tích văn bản ===================== -->
        <template v-if="kind === 'phan_tich' || kind === 'tom_tat'">
          <h3>1. Văn bản cần {{ kind === 'tom_tat' ? 'tóm tắt' : 'phân tích' }}</h3>
          <div class="seg narrow" style="margin-bottom:.7rem">
            <button :class="{ on: src === 'file' }" @click="src = 'file'">Tải tệp lên</button>
            <button :class="{ on: src === 'doc' }" @click="src = 'doc'">Tài liệu trong kho</button>
            <button :class="{ on: src === 'text' }" @click="src = 'text'">Dán nội dung</button>
          </div>
          <FileDrop v-if="src === 'file'" v-model="files" :multiple="kind === 'tom_tat'" />
          <DocPicker v-if="src === 'doc'" v-model="docs" :multiple="kind === 'tom_tat'" />
          <p v-if="kind === 'tom_tat' && src !== 'text'" :class="multi ? 'note small' : 'muted small'"><Icon name="layers" :size="13" />
            {{ multi ? `${nSrc} văn bản: tóm tắt từng văn bản rồi so sánh điểm giống, điểm khác (tối đa 10).` : 'Chọn từ 2 văn bản trở lên để tóm tắt từng văn bản và so sánh điểm giống, khác.' }}</p>
          <textarea v-if="src === 'text'" v-model="f.text" rows="10" class="field" placeholder="Dán toàn văn văn bản (tối thiểu 80 ký tự)…" />
        </template>
        <template v-if="kind === 'tom_tat'">
          <h3>2. {{ multi ? 'Trọng tâm so sánh (tùy chọn)' : 'Trọng tâm cần tóm tắt kỹ (tùy chọn)' }}</h3>
          <input v-model="f.yeu_cau" class="field" placeholder="Ví dụ: Nêu kỹ các nhiệm vụ giao cho đơn vị và thời hạn thực hiện" />
          <p class="muted small">Bố cục bản tóm tắt tự chọn theo loại văn bản (luật, nghị định, kế hoạch, báo cáo, công văn, tờ trình…).</p>
          <template v-if="!multi"><h3>3. Phân tích chuyên sâu</h3>
          <label class="small row"><input v-model="f.phan_tich_sau" type="checkbox" /> Phân tích chuyên sâu ngay sau khi tóm tắt (bộ tiêu chí ngành, điều luật, tiền lệ của đơn vị)</label>
          <p class="muted small">Không chọn: tóm tắt xong, hệ thống hỏi đồng chí có cần phân tích hay không.</p></template>
        </template>
        <template v-if="kind === 'phan_tich'">
          <h3>2. Bộ tiêu chí phân tích của ngành</h3>
          <div class="choice-grid">
            <label v-for="c in cat.criteria" :key="c.name" :class="['choice', { on: f.bo_tieu_chi === c.name }]">
              <input v-model="f.bo_tieu_chi" type="radio" :value="c.name" />
              <b>{{ c.description }}</b><span class="muted small">{{ c.so_tieu_chi }} tiêu chí · {{ c.nhom.slice(0, 4).join(', ') }}{{ c.nhom.length > 4 ? '…' : '' }}</span>
            </label>
          </div>
          <h3>3. Yêu cầu riêng (tùy chọn)</h3>
          <input v-model="f.yeu_cau" class="field" placeholder="Ví dụ: Văn bản ảnh hưởng thế nào tới việc cấp phát chứng thư số của đơn vị?" />
          <p class="muted small">Yêu cầu riêng được đưa thành tiêu chí đầu tiên của báo cáo.</p>
        </template>

        <!-- ===================== Xử lý công văn (1.6.0: tối giản – chỉ nạp tài liệu) ===================== -->
        <template v-if="kind === 'soan_thao'">
          <h3>Hình thức</h3>
          <div class="choice-grid">
            <label v-for="m in modes" :key="m.id" :class="['choice', { on: f.che_do === m.id }]">
              <input v-model="f.che_do" type="radio" :value="m.id" />
              <b>{{ m.ten }}</b><span class="muted small">{{ m.mo_ta }}</span>
            </label>
          </div>

          <template v-if="isGopY">
            <h3>1. Văn bản cần tham gia ý kiến *</h3>
            <p class="muted small">Nạp một hoặc nhiều dự thảo, kèm công văn đề nghị tham gia ý kiến (nếu có). Hệ thống tự nhận dự thảo
              (tên tệp hoặc phần đầu có chữ “dự thảo”) và công văn đề nghị (số hiệu, ngày, cơ quan đưa vào phần căn cứ).</p>
            <FileDrop v-model="files" multiple />
          </template>
          <template v-else>
            <h3>1. Văn bản cần xử lý *</h3>
            <p class="muted small">Công văn đến cần trả lời, hoặc tài liệu về chủ đề cần có công văn gửi đi. Hệ thống đọc nội dung,
              rút ra chủ đề, tìm căn cứ pháp lý và quan điểm đơn vị đã nêu, lập dàn ý để đồng chí duyệt rồi viết.</p>
            <FileDrop v-model="files" multiple />
          </template>
          <label class="small" style="display:block;margin-top:.6rem">Yêu cầu, định hướng (tùy chọn)
            <textarea v-model="f.yeu_cau_them" rows="2" class="field"
                      :placeholder="isGopY ? 'Ví dụ: tập trung nội dung chữ ký số chuyên dùng; nhấn mạnh thẩm quyền của Ban Cơ yếu Chính phủ'
                        : 'Ví dụ: đề nghị cấp bổ sung 20 thiết bị lưu khóa; trả lời theo hướng đồng ý, nêu điều kiện bảo đảm an toàn'" /></label>

          <h3>2. Tài liệu tham khảo thêm (tùy chọn)</h3>
          <p class="muted small">Hệ thống tự tra kho văn bản chuẩn (luật, quy định – khi nội dung có liên quan) và kho văn bản tham mưu
            (quan điểm, văn phong của đơn vị). Đưa thêm tài liệu khác nếu cần làm cơ sở lập luận.</p>
          <FileDrop v-model="refFiles" multiple compact />
          <DocPicker v-model="docs" multiple />
          <label v-if="!isGopY" class="small row" style="margin-top:.6rem"><input v-model="f.auto_confirm" type="checkbox" />
            Không cần duyệt dàn ý (viết luôn sau khi lập dàn ý)</label>
          <label v-else class="small row" style="margin-top:.6rem"><input v-model="f.auto_confirm" type="checkbox" />
            Không cần duyệt danh sách ý kiến</label>
        </template>

        <!-- ===================== Tổng hợp báo cáo ===================== -->
        <template v-if="kind === 'tong_hop'">
          <h3>1. Tài liệu đầu vào *</h3>
          <p class="muted small">Báo cáo, kết quả, số liệu của các đơn vị, biên bản… – tải tệp lên hoặc chọn trong kho, không giới hạn loại.</p>
          <FileDrop v-model="files" multiple />
          <DocPicker v-model="docs" multiple />
          <h3>2. Mẫu báo cáo</h3>
          <div class="seg narrow" style="margin-bottom:.6rem">
            <button :class="{ on: mauSrc === 'tep' }" @click="mauSrc = 'tep'">Mẫu của đồng chí</button>
            <button :class="{ on: mauSrc === 'co_san' }" @click="mauSrc = 'co_san'">Mẫu có sẵn</button>
            <button :class="{ on: mauSrc === 'tu_dong' }" @click="mauSrc = 'tu_dong'">Để hệ thống đề xuất bố cục</button>
          </div>
          <template v-if="mauSrc === 'tep'">
            <FileDrop v-model="mauFiles" :multiple="false" compact />
            <p class="muted small">Tệp mẫu (.docx, .md…) có các đề mục đánh số (I., 1., 1.1., a)…) hoặc in đậm, có thể kèm lời hướng dẫn trong
              ngoặc dưới mỗi mục. Phần đầu (quốc hiệu, tên cơ quan) và phần cuối (Nơi nhận, người ký) của mẫu được giữ nguyên.</p>
          </template>
          <div v-else-if="mauSrc === 'co_san'" class="choice-grid">
            <label v-for="r in cat.reports" :key="r.name" :class="['choice', { on: f.skill === r.name }]">
              <input v-model="f.skill" type="radio" :value="r.name" /><b>{{ r.description }}</b><span class="muted small">{{ r.name }}</span>
            </label>
          </div>
          <p v-else class="muted small">Hệ thống đề xuất bố cục theo yêu cầu và nội dung các tài liệu (tình hình chung, kết quả, tồn tại, phương hướng, kiến nghị…).</p>
          <h3>3. Thông tin báo cáo</h3>
          <div class="form-grid wide">
            <label>Tiêu đề *<input v-model="f.title" placeholder="Báo cáo kết quả công tác bảo mật thông tin quý IV năm 2026" /></label>
            <label>Yêu cầu, trọng tâm (tùy chọn)<textarea v-model="f.yeu_cau_bc" rows="3" class="field"
              placeholder="Ví dụ: tập trung kết quả triển khai chữ ký số; nêu rõ khó khăn của từng đơn vị; kỳ báo cáo từ 01/10 đến 31/12" /></label>
            <template v-if="mauSrc === 'co_san'">
              <label v-for="p in params" :key="p.ten">{{ p.nhan }}<input v-model="f.params[p.ten]" :type="p.kieu === 'date' ? 'date' : 'text'" /></label>
            </template>
          </div>
          <p class="muted small">Nội dung từng tài liệu được chắt lọc vào đúng mục của mẫu; mỗi mục viết theo mẫu câu, văn phong của kho văn bản tham mưu.
            Số liệu tổng hợp do chương trình tính, mỗi ý ghi nguồn để đối chiếu.</p>
        </template>

        <div class="row" style="margin-top:1.2rem">
          <button class="btn" :disabled="!valid || busy" @click="create"><Icon name="play" :size="15" /> {{ busy ? 'Đang tạo…' : 'Bắt đầu' }}</button>
          <span class="muted small">{{ hint }}</span>
        </div>
      </div>

      <aside class="card how">
        <h3><Icon name="steps" :size="16" /> Quy trình xử lý</h3>
        <StepTimeline :steps="meta.steps.map((n, i) => ({ id: String(i), name: n[0], detail: n[1], status: 'cho' }))" compact />
        <p class="muted small" style="margin-top:.6rem">{{ meta.note }}</p>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { refreshActive } from '../tasks'
import { toast } from '../ui'
import DocPicker from '../components/DocPicker.vue'
import FileDrop from '../components/FileDrop.vue'
import Icon from '../components/Icon.vue'
import PageHeader from '../components/PageHeader.vue'
import StepTimeline from '../components/StepTimeline.vue'

const route = useRoute(), router = useRouter()
const kind = computed(() => route.params.kind)
const cat = ref({ criteria: [], drafts: [], reports: [], gop_y: { khia_canh: [] } })
const files = ref([]), cvFiles = ref([]), refFiles = ref([]), mauFiles = ref([]), docs = ref([]), src = ref('file'), busy = ref(false), mauSrc = ref('tep')
const f = reactive({ text: '', bo_tieu_chi: '', yeu_cau: '', mau: '', chu_de: '', muc_dich: '', yeu_cau_them: '', co_quan_cap_tren: '',
  don_vi: '', ky_hieu: '', dia_danh: '', noi_nhan: '', nguoi_ky: '', auto_confirm: false, phan_tich_sau: false, yeu_cau_bc: '', skill: '', title: '', params: {},
  cv_co_quan: '', cv_so_hieu: '', cv_ngay: '', ten_du_thao: '', che_do: '' })

const META = {
  tom_tat: { title: 'Tóm tắt văn bản', icon: 'file', desc: 'Tóm tắt chuyên sâu theo bố cục của loại văn bản; cuối bản tóm tắt có một đoạn ngắn về nội dung liên quan đến ngành.',
    note: 'Tóm tắt xong, hệ thống hỏi có cần phân tích chuyên sâu không. Phân tích dùng lại kết quả tóm tắt (không đọc lại văn bản) nên nhanh hơn chạy riêng.',
    steps: [['Tiếp nhận, chuyển đổi', 'Đọc tệp, nhận dạng ký tự nếu là bản scan'], ['Nhận dạng loại văn bản', 'Chia phần; chương trình trích thời hạn, nhiệm vụ'],
      ['Đọc kỹ từng phần', 'Ghi chép chi tiết, giữ nguyên số liệu'], ['Viết bản tóm tắt', 'Bố cục theo loại văn bản'],
      ['Nội dung liên quan đến ngành', 'Chương trình dò đoạn liên quan; một đoạn phân tích ngắn'], ['Hoàn thiện', 'Đánh dấu số liệu cần đối chiếu'], ['Phân tích chuyên sâu (tùy chọn)', 'Hỏi đồng chí sau khi tóm tắt xong']] },
  phan_tich: { title: 'Phân tích văn bản mới', icon: 'scan', desc: 'Tóm tắt và chỉ ra các vấn đề liên quan đến ngành, có trích dẫn căn cứ; chạy nền, theo dõi từng bước.',
    note: 'Trên máy chủ CPU, văn bản 20–30 trang có thể mất vài chục phút. Tác vụ tự nhường máy chủ mô hình khi có người hỏi đáp trực tiếp.',
    steps: [['Tiếp nhận, chuyển đổi', 'Đọc tệp, nhận dạng ký tự nếu là bản scan'], ['Cấu trúc, trích xuất', 'Chương trình trích thời hạn, nhiệm vụ, văn bản viện dẫn'],
      ['Tóm tắt', 'Từng phần, rồi toàn văn'], ['Đối chiếu cơ sở tri thức', 'Văn bản chuẩn, hiệu lực; tài liệu nội bộ liên quan'],
      ['Áp bộ tiêu chí ngành', 'Mỗi tiêu chí: tìm đoạn liên quan → nhận định có trích dẫn'], ['Lập báo cáo', 'Khung báo cáo cố định'], ['Kiểm chứng', 'Trích dẫn, số liệu có thật trong văn bản']] },
  soan_thao: { title: 'Xử lý công văn – gửi đi theo chủ đề', icon: 'pen', desc: 'Nạp văn bản cần xử lý: hệ thống nắm nội dung, tra luật và quan điểm, văn phong của đơn vị, lập dàn ý để đồng chí duyệt, viết công văn, xuất DOCX.',
    note: 'Dự thảo do AI hỗ trợ soạn; người ký duyệt chịu trách nhiệm nội dung. Bản kèm căn cứ giúp rà soát từng ý.',
    steps: [['Đọc văn bản, thu thập căn cứ', 'Văn bản cần xử lý; luật, quy định (nguyên văn); tiền lệ của đơn vị'], ['Lập dàn ý', 'Ý chính và căn cứ cho từng phần'],
      ['Chờ xác nhận dàn ý', 'Đồng chí sửa, duyệt dàn ý'], ['Viết từng phần', 'Mỗi phần chỉ dùng căn cứ đã gắn'], ['Kiểm chứng', 'Đánh dấu câu chưa có căn cứ'], ['Hoàn thiện thể thức', 'Bản sạch và bản kèm căn cứ']] },
  tong_hop: { title: 'Tổng hợp báo cáo', icon: 'merge', desc: 'Lập báo cáo theo mẫu của đồng chí từ các tài liệu riêng lẻ: chắt lọc nội dung vào từng mục, viết theo văn phong của đơn vị; số liệu do chương trình tính.',
    note: 'Ý và số liệu mô hình đưa ra nhưng không có trong tài liệu gốc bị loại tự động và ghi vào cảnh báo. Mỗi ý trong báo cáo ghi nguồn [S#] để đối chiếu.',
    steps: [['Đọc tài liệu, mẫu', 'Tệp tải lên và tài liệu trong kho'], ['Nhận diện bố cục mẫu', 'Các mục, hướng dẫn; không có mẫu: đề xuất bố cục'],
      ['Chắt lọc theo mục', 'Từng tài liệu: ý thuộc mục nào, số liệu'], ['Tính bảng số liệu', 'Chương trình cộng tổng theo chỉ tiêu'],
      ['Viết từng mục', 'Theo mẫu câu, văn mẫu của kho văn bản tham mưu'], ['Kiểm chứng, phụ lục', 'Bảng số liệu, danh mục nguồn']] },
}
// Công văn – hình thức tham gia ý kiến: cùng phân hệ soạn thảo, quy trình rà soát dự thảo
const GOPY_META = {
 title: 'Xử lý công văn – tham gia ý kiến dự thảo', icon: 'quote', desc: 'Nạp một hoặc nhiều dự thảo: đề nghị sửa trực tiếp từng nội dung kèm lý do theo luật, quan điểm và văn phong của đơn vị; công văn Căn cứ → Nội dung tham gia ý kiến → Đề xuất, kiến nghị.',
    note: 'Vị trí (điều, khoản) và các phát hiện về thuật ngữ, căn cứ do chương trình xác định; nhận xét của mô hình luôn kèm điều luật tra được để đồng chí kiểm tra.',
    steps: [['Tiếp nhận', 'Dự thảo, công văn đề nghị'], ['Thuật ngữ', 'Danh mục ngành; định nghĩa trong kho văn bản chuẩn'], ['Căn cứ pháp lý', 'Hiệu lực, thiếu căn cứ'],
      ['Nhiệm vụ của ngành', 'Chủ thể, thẩm quyền so với luật'], ['Kỹ thuật', 'Bảo mật, ký số, xác thực'], ['Duyệt ý kiến', 'Đồng chí chọn, sửa từng ý'],
      ['Hoàn thiện công văn', 'Đề nghị sửa trực tiếp từng nội dung, kèm lý do']] }
const meta = computed(() => (kind.value === 'soan_thao' && isGopY.value
  ? { ...META.soan_thao, ...GOPY_META, icon: 'pen' } : META[kind.value] || META.phan_tich))
const tpl = computed(() => cat.value.drafts.find((d) => d.name === f.mau))
const modes = computed(() => tpl.value?.che_do || [])
const isGopY = computed(() => kind.value === 'soan_thao' && f.che_do === 'gop_y' && modes.value.some((m) => m.id === 'gop_y'))
watch(() => f.mau, () => { f.che_do = modes.value[0]?.id || '' })
const params = computed(() => cat.value.reports.find((r) => r.name === f.skill)?.params || [])
const upIds = computed(() => files.value.filter((x) => x.id).map((x) => x.id))
const nSrc = computed(() => (src.value === 'file' ? upIds.value.length : src.value === 'doc' ? docs.value.length : 1))
const multi = computed(() => kind.value === 'tom_tat' && src.value !== 'text' && nSrc.value > 1)
const valid = computed(() => {
  if (files.value.some((x) => x.uploading)) return false
  if (multi.value) return nSrc.value <= 10
  if (['phan_tich', 'tom_tat'].includes(kind.value)) return src.value === 'file' ? upIds.value.length > 0 : src.value === 'doc' ? docs.value.length > 0 : f.text.trim().length >= 80
  if (kind.value === 'soan_thao' && refFiles.value.some((x) => x.uploading)) return false
  if (kind.value === 'soan_thao' && isGopY.value) return upIds.value.length > 0
  if (kind.value === 'soan_thao') return f.mau && (upIds.value.length > 0 || f.yeu_cau_them.trim().length >= 5)
  if (mauFiles.value.some((x) => x.uploading)) return false
  const mauOk = mauSrc.value === 'tep' ? mauFiles.value.some((x) => x.id) : mauSrc.value === 'co_san' ? !!f.skill : true
  return mauOk && f.title.trim().length >= 3 && (docs.value.length || upIds.value.length)
})
const hint = computed(() => (valid.value ? 'Tác vụ chạy nền – có thể chuyển sang việc khác, theo dõi ở thanh bên.' : 'Điền các mục bắt buộc (*)'))

onMounted(async () => {
  if (kind.value === 'gop_y') {  // liên kết cũ (1.4.0): tham gia ý kiến nay là hình thức của Công văn trong phân hệ soạn thảo
    router.replace({ path: '/tac-vu/moi/soan_thao', query: { mau: 'soan-cong-van-gop-y', che_do: 'gop_y' } }); return
  }
  cat.value = await api.get('/agent/catalog')
  f.bo_tieu_chi = cat.value.criteria.find((c) => c.mac_dinh)?.name || cat.value.criteria[0]?.name || ''
  // 1.6.0: phân hệ chỉ còn Xử lý công văn (mẫu Công văn: gửi đi theo chủ đề / tham gia ý kiến dự thảo)
  f.mau = cat.value.drafts.find((d) => d.name === 'soan-cong-van-gop-y')?.name || cat.value.drafts[0]?.name || ''
  await nextTick()  // watch(f.mau) đặt hình thức mặc định trước, sau đó áp hình thức trong liên kết (?che_do=gop_y)
  if (route.query.che_do && modes.value.some((m) => m.id === route.query.che_do)) f.che_do = String(route.query.che_do)
  f.skill = cat.value.reports.find((r) => r.name === 'tong-hop-bao-cao-chung')?.name || cat.value.reports[0]?.name || ''
  if (route.query.docs) docs.value = String(route.query.docs).split(',').filter(Boolean).map((id) => ({ doc_id: id, title: id }))
})
watch(kind, () => { files.value = []; cvFiles.value = []; refFiles.value = []; mauFiles.value = []; docs.value = [] })
watch(isGopY, () => { files.value = []; cvFiles.value = [] })

async function create() {
  busy.value = true
  try {
    let input = {}, title = '', kindOut = kind.value
    if (multi.value) {  // 1.6.0: nhiều văn bản → tóm tắt từng văn bản rồi so sánh
      kindOut = 'tom_tat_nhieu'
      input = { yeu_cau: f.yeu_cau.trim(), ...(src.value === 'file' ? { upload_ids: upIds.value } : { doc_ids: docs.value.map((d) => d.doc_id) }) }
    } else if (['phan_tich', 'tom_tat'].includes(kind.value)) {
      input = kind.value === 'tom_tat' ? { yeu_cau: f.yeu_cau.trim(), ...(f.phan_tich_sau ? { phan_tich_sau: {} } : {}) } : { bo_tieu_chi: f.bo_tieu_chi, yeu_cau: f.yeu_cau.trim() }
      if (src.value === 'file') input.upload_id = upIds.value[0]
      else if (src.value === 'doc') input.doc_id = docs.value[0].doc_id
      else input.text = f.text
    } else if (kind.value === 'soan_thao') {
      // 1.6.0 – Xử lý công văn: chỉ tài liệu; thể thức (đơn vị, nơi nhận…) hệ thống tự điền theo tài khoản, văn bản đến
      const ref = refFiles.value.filter((x) => x.id).map((x) => x.id)
      input = isGopY.value
        ? { mau: f.mau, che_do: 'gop_y', upload_ids: upIds.value, ref_upload_ids: ref, ref_doc_ids: docs.value.map((d) => d.doc_id),
            yeu_cau_them: f.yeu_cau_them.trim(), auto_confirm: f.auto_confirm }
        : { mau: f.mau, che_do: f.che_do, chinh_ids: upIds.value, ref_upload_ids: ref, doc_ids: docs.value.map((d) => d.doc_id),
            yeu_cau_them: f.yeu_cau_them.trim(), auto_confirm: f.auto_confirm }
    } else {
      input = { doc_ids: docs.value.map((d) => d.doc_id), upload_ids: upIds.value, yeu_cau: f.yeu_cau_bc.trim(),
        ...(mauSrc.value === 'tep' ? { mau_upload_id: mauFiles.value.find((x) => x.id)?.id } : {}),
        ...(mauSrc.value === 'co_san' ? { skill: f.skill, params: f.params } : {}) }
      title = f.title
    }
    const t = await api.post('/agent/tasks', { kind: kindOut, title, input })
    refreshActive()
    toast('Đã tạo tác vụ – đang xử lý nền.')
    router.push('/tac-vu/' + t.id)
  } catch (e) { toast(e.message, 'err') } finally { busy.value = false }
}
</script>
