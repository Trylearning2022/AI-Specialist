<template>
  <!-- Quản trị tài khoản, phòng ban, vai trò. Keycloak lo đăng nhập (mật khẩu, OTP); phân quyền do hệ thống quản lý:
       phòng ban (cây trực thuộc) → vai trò (quyen chức năng, phạm vi dữ liệu, cấp độ mật) → tài khoản.
       1.7.0: giao diện danh sách + ngăn trượt (drawer) để tạo/sửa, xem trước quyền hiệu lực. -->
  <div class="acc-admin">
    <div class="aa-head">
      <div class="seg narrow">
        <button :class="{ on: sub === 'tk' }" @click="sub = 'tk'"><Icon name="users" :size="14" /> Tài khoản <span class="seg-n">{{ accounts.length }}</span></button>
        <button :class="{ on: sub === 'vt' }" @click="sub = 'vt'"><Icon name="shield" :size="14" /> Vai trò <span class="seg-n">{{ roles.length }}</span></button>
        <button :class="{ on: sub === 'pb' }" @click="sub = 'pb'"><Icon name="folder" :size="14" /> Phòng ban <span class="seg-n">{{ depts.length }}</span></button>
      </div>
      <span class="grow" />
      <button v-if="sub === 'tk'" class="btn" @click="openAcc()"><Icon name="plus" :size="15" /> Tạo tài khoản</button>
      <button v-if="sub === 'vt'" class="btn" @click="openRole()"><Icon name="plus" :size="15" /> Thêm vai trò</button>
      <button v-if="sub === 'pb'" class="btn" @click="openDept()"><Icon name="plus" :size="15" /> Thêm phòng ban</button>
    </div>

    <!-- ===================== Tài khoản ===================== -->
    <template v-if="sub === 'tk'">
      <div class="aa-stats">
        <button :class="['aa-stat', { on: qState === '' }]" @click="qState = ''"><span class="aa-stat-v">{{ accounts.length }}</span><span>Tổng số</span></button>
        <button :class="['aa-stat ok', { on: qState === 'on' }]" @click="qState = 'on'"><span class="aa-stat-v">{{ accounts.filter((a) => !a.khoa).length }}</span><span>Đang hoạt động</span></button>
        <button :class="['aa-stat err', { on: qState === 'off' }]" @click="qState = 'off'"><span class="aa-stat-v">{{ accounts.filter((a) => a.khoa).length }}</span><span>Đã khóa</span></button>
        <button v-if="pending.length" class="aa-stat warn" @click="showPending = !showPending"><span class="aa-stat-v">{{ pending.length }}</span><span>Chưa khai báo quyền</span></button>
      </div>

      <div v-if="pending.length && showPending" class="aa-callout">
        <Icon name="info" :size="17" />
        <div class="grow">
          <b>Người dùng đã có trên Keycloak, chưa khai báo phân quyền</b>
          <p class="muted small">Đang dùng quyền mặc định theo vai trò Keycloak (user / reviewer / admin). Khai báo để áp phòng ban, vai trò, phạm vi dữ liệu.</p>
          <div class="aa-pending">
            <button v-for="u in pending" :key="u.username" class="aa-pchip" @click="declare(u)">
              <span class="aa-av sm" :style="avStyle(u.username)">{{ initials(u.ho_ten || u.username) }}</span>{{ u.ho_ten || u.username }}
              <Icon name="plus" :size="13" /></button>
          </div>
        </div>
      </div>

      <div class="card aa-list">
        <div class="aa-toolbar">
          <div class="aa-search"><Icon name="search" :size="15" /><input v-model="q" placeholder="Tìm theo họ tên, tên đăng nhập, email" /></div>
          <select v-model="qDept"><option value="">Mọi phòng ban</option><option v-for="d in deptTree" :key="d.ma" :value="d.ma">{{ '\u00a0\u00a0'.repeat(d.cap) }}{{ d.ten }}</option></select>
          <select v-model="qRole"><option value="">Mọi vai trò</option><option v-for="r in roles" :key="r.ma" :value="r.ma">{{ r.ten }}</option></select>
        </div>
        <div class="aa-table">
          <div class="aa-tr aa-th"><span>Cán bộ</span><span>Phòng ban</span><span>Vai trò</span><span>Mật</span><span>Trạng thái</span><span /></div>
          <div v-for="a in shownAcc" :key="a.username" :class="['aa-tr', { off: a.khoa }]" @click="openAcc(a)">
            <span class="aa-who">
              <span class="aa-av" :style="avStyle(a.username)">{{ initials(a.ho_ten || a.username) }}</span>
              <span class="aa-who-t"><b class="clamp1">{{ a.ho_ten }}</b><span class="muted small clamp1">{{ a.username }}{{ a.email ? ' · ' + a.email : '' }}</span></span>
            </span>
            <span class="small clamp1">{{ deptName(a.phong_ban) || '—' }}</span>
            <span class="aa-chips">
              <span v-for="m in a.vai_tro.slice(0, 2)" :key="m" class="aa-role">{{ roleName(m) }}</span>
              <span v-if="a.vai_tro.length > 2" class="aa-role more">+{{ a.vai_tro.length - 2 }}</span>
              <span v-if="!a.vai_tro.length" class="muted small">Chưa gán</span>
            </span>
            <span><span :class="['aa-mat', 'm' + a.cap_do]">{{ DO_MAT[a.cap_do] }}</span></span>
            <span><span :class="['aa-status', a.khoa ? 'off' : 'on']"><i />{{ a.khoa ? 'Đã khóa' : 'Hoạt động' }}</span>
              <span v-if="!a.keycloak && meta.keycloak" class="muted small aa-nokc" title="Chưa liên kết người dùng Keycloak">· chưa liên kết</span></span>
            <span class="aa-acts" @click.stop>
              <button class="icon-btn xs" title="Sửa" @click="openAcc(a)"><Icon name="edit" :size="14" /></button>
              <button v-if="a.username !== me" class="icon-btn xs" :title="a.khoa ? 'Mở khóa' : 'Khóa'" @click="lock(a)"><Icon :name="a.khoa ? 'check' : 'lock'" :size="14" /></button>
              <button v-if="a.keycloak && meta.keycloak" class="icon-btn xs" title="Đặt lại mật khẩu" @click="resetPw(a)"><Icon name="refresh" :size="14" /></button>
              <button v-if="a.username !== me" class="icon-btn xs danger" title="Xóa khai báo" @click="del(a)"><Icon name="trash" :size="14" /></button>
            </span>
          </div>
        </div>
        <div v-if="!shownAcc.length" class="empty"><Icon name="users" :size="28" /><p>{{ accounts.length ? 'Không có tài khoản phù hợp bộ lọc.' : 'Chưa có tài khoản nào được khai báo.' }}</p>
          <button v-if="!accounts.length" class="btn sm" @click="openAcc()"><Icon name="plus" :size="14" /> Tạo tài khoản đầu tiên</button></div>
      </div>
    </template>

    <!-- ===================== Vai trò ===================== -->
    <template v-if="sub === 'vt'">
      <p class="muted small aa-intro">Vai trò gom quyền chức năng, phạm vi dữ liệu và cấp độ mật. Một tài khoản có thể có nhiều vai trò – quyền hiệu lực là hợp quyền các vai trò.</p>
      <div class="aa-cards">
        <div v-for="r in roles" :key="r.ma" class="card aa-rcard" @click="openRole(r)">
          <div class="aa-rcard-h">
            <span class="aa-ricon"><Icon :name="r.quyen.includes('tai_khoan') || r.quyen.includes('quan_tri') ? 'shield' : r.quyen.includes('du_lieu_duyet') ? 'check' : 'users'" :size="17" /></span>
            <div class="grow"><b>{{ r.ten }}</b><div class="muted small">{{ r.ma }}</div></div>
            <span v-if="r.he_thong" class="tag">Mặc định</span>
          </div>
          <p class="small aa-rdesc">{{ r.mo_ta || 'Chưa có mô tả.' }}</p>
          <div class="aa-rmeta small">
            <span><Icon name="folder" :size="13" /> {{ deptName(r.phong_ban) || 'Toàn đơn vị' }}</span>
            <span><Icon name="layers" :size="13" /> {{ meta.pham_vi?.[r.pham_vi] }}</span>
            <span><Icon name="lock" :size="13" /> Mật tối đa: {{ DO_MAT[r.cap_do_toi_da] }}</span>
          </div>
          <div class="aa-pbar" :title="`${r.quyen.length}/${permKeys.length} quyền`"><i :style="{ width: (100 * r.quyen.length / (permKeys.length || 1)) + '%' }" /></div>
          <div class="aa-chips">
            <span v-for="p in r.quyen.slice(0, 5)" :key="p" class="aa-role soft">{{ shortPerm(p) }}</span>
            <span v-if="r.quyen.length > 5" class="aa-role more">+{{ r.quyen.length - 5 }}</span>
          </div>
          <div class="aa-rfoot small muted"><Icon name="users" :size="13" /> {{ usersOf(r.ma) }} tài khoản
            <span class="grow" />
            <button v-if="!r.he_thong" class="icon-btn xs danger" title="Xóa vai trò" @click.stop="delRole(r)"><Icon name="trash" :size="14" /></button>
          </div>
        </div>
      </div>
    </template>

    <!-- ===================== Phòng ban ===================== -->
    <template v-if="sub === 'pb'">
      <p class="muted small aa-intro">Mã phòng ban là mã “đơn vị” gắn trên tài liệu khi nạp: cán bộ xem tài liệu của phòng ban mình (và phòng ban trực thuộc, tùy vai trò) cùng tài liệu dùng chung.</p>
      <div class="card aa-tree">
        <div v-for="d in deptTree" :key="d.ma" class="aa-node" :style="{ '--lv': d.cap }">
          <span class="aa-node-ico"><Icon name="folder" :size="16" /></span>
          <div class="grow"><b>{{ d.ten }}</b> <code class="aa-code">{{ d.ma }}</code></div>
          <span class="aa-count" :title="'Số tài khoản'"><Icon name="users" :size="13" /> {{ countIn(d.ma) }}</span>
          <button class="icon-btn xs" title="Thêm phòng ban trực thuộc" @click="openDept(null, d.ma)"><Icon name="plus" :size="14" /></button>
          <button class="icon-btn xs" title="Sửa" @click="openDept(d)"><Icon name="edit" :size="14" /></button>
          <button class="icon-btn xs danger" title="Xóa" @click="delDept(d)"><Icon name="trash" :size="14" /></button>
        </div>
        <div v-if="!depts.length" class="empty"><Icon name="folder" :size="28" /><p>Chưa có phòng ban.</p>
          <button class="btn sm" @click="openDept()"><Icon name="plus" :size="14" /> Thêm phòng ban</button></div>
      </div>
    </template>

    <!-- ===================== Ngăn trượt: tài khoản ===================== -->
    <Teleport to="body">
      <div v-if="drawer" class="aa-scrim" @click.self="drawer = ''">
        <aside class="aa-drawer" role="dialog" aria-modal="true">
          <template v-if="drawer === 'tk'">
            <header class="aa-dh">
              <span class="aa-av lg" :style="avStyle(f.username || 'x')">{{ initials(f.ho_ten || f.username || '?') }}</span>
              <div class="grow"><h3>{{ edit ? f.ho_ten || f.username : 'Tạo tài khoản' }}</h3>
                <p class="muted small">{{ edit ? f.username : meta.keycloak ? 'Hệ thống tạo người dùng Keycloak và cấp mật khẩu tạm.' : 'Chế độ thử nghiệm: chỉ khai báo phân quyền.' }}</p></div>
              <button class="icon-btn" title="Đóng" @click="drawer = ''"><Icon name="x" :size="18" /></button>
            </header>
            <div class="aa-db">
              <section>
                <h4>Thông tin cán bộ</h4>
                <div class="aa-fields">
                  <label><span>Họ và tên <em>*</em></span><input v-model="f.ho_ten" placeholder="Nguyễn Văn A" @input="suggestUser" /></label>
                  <label><span>Tên đăng nhập <em>*</em></span><input v-model="f.username" :disabled="!!edit" placeholder="nguyenvana" @input="userTouched = true" />
                    <small v-if="!edit && f.username && !userOk" class="err">3–64 ký tự: chữ thường, số, dấu chấm, gạch</small></label>
                  <label class="full">Email <input v-model="f.email" placeholder="(tùy chọn)" /></label>
                  <label class="full">Phòng ban<select v-model="f.phong_ban"><option value="">(chưa xếp phòng ban)</option>
                    <option v-for="d in deptTree" :key="d.ma" :value="d.ma">{{ '\u00a0\u00a0\u00a0'.repeat(d.cap) }}{{ d.ten }}</option></select></label>
                </div>
              </section>
              <section>
                <h4>Vai trò <span class="muted small">· chọn một hoặc nhiều</span></h4>
                <div class="aa-pick">
                  <label v-for="r in roles" :key="r.ma" :class="['aa-pick-i', { on: f.vai_tro.includes(r.ma) }]">
                    <input v-model="f.vai_tro" type="checkbox" :value="r.ma" />
                    <span class="aa-check"><Icon name="check" :size="13" /></span>
                    <span class="grow"><b>{{ r.ten }}</b><span class="muted small">{{ r.mo_ta || r.quyen.length + ' quyền' }}</span></span>
                    <span v-if="r.phong_ban" class="tag">{{ deptName(r.phong_ban) }}</span>
                  </label>
                </div>
              </section>
              <section>
                <h4>Cấp độ mật được cấp</h4>
                <div class="seg aa-seg">
                  <button v-for="i in capLevels" :key="i" :class="{ on: f.cap_do === i }" @click="f.cap_do = i">{{ DO_MAT[i] }}</button>
                </div>
                <p v-if="f.cap_do > 0 && !roleHasMat" class="aa-hint warn"><Icon name="alert" :size="13" /> Chỉ có hiệu lực khi tài khoản có vai trò mang quyền “kho Mật”.</p>
              </section>
              <section class="aa-eff">
                <h4>Quyền hiệu lực <span class="muted small">· {{ effPerms.length }} quyền</span></h4>
                <div v-if="effPerms.length" class="aa-effg">
                  <div v-for="g in groupedEff" :key="g.ten"><span class="muted small">{{ g.ten }}</span>
                    <div class="aa-chips"><span v-for="p in g.items" :key="p" class="aa-role soft">{{ meta.quyen[p] }}</span></div></div>
                </div>
                <p v-else class="muted small">Chưa chọn vai trò – tài khoản không dùng được chức năng nào.</p>
              </section>
            </div>
            <footer class="aa-df">
              <template v-if="edit && edit !== me">
                <button class="btn ghost sm" @click="lock(curAcc)"><Icon :name="curAcc?.khoa ? 'check' : 'lock'" :size="14" /> {{ curAcc?.khoa ? 'Mở khóa' : 'Khóa' }}</button>
                <button v-if="curAcc?.keycloak && meta.keycloak" class="btn ghost sm" @click="resetPw(curAcc)"><Icon name="refresh" :size="14" /> Đặt lại mật khẩu</button>
              </template>
              <span class="grow" />
              <button class="btn ghost" @click="drawer = ''">Hủy</button>
              <button class="btn" :disabled="busy || !valid" @click="saveAcc"><Icon name="check" :size="15" /> {{ edit ? 'Lưu thay đổi' : 'Tạo tài khoản' }}</button>
            </footer>
          </template>

          <!-- ===================== Ngăn trượt: vai trò ===================== -->
          <template v-if="drawer === 'vt'">
            <header class="aa-dh">
              <span class="aa-ricon lg"><Icon name="shield" :size="20" /></span>
              <div class="grow"><h3>{{ rf.editing ? rf.ten : 'Thêm vai trò' }}</h3>
                <p class="muted small">{{ rf.editing ? rf.ma + (rf.he_thong ? ' · vai trò mặc định' : '') : 'Gom quyền chức năng, phạm vi dữ liệu, cấp độ mật' }}</p></div>
              <button class="icon-btn" title="Đóng" @click="drawer = ''"><Icon name="x" :size="18" /></button>
            </header>
            <div class="aa-db">
              <section>
                <h4>Thông tin</h4>
                <div class="aa-fields">
                  <label><span>Tên vai trò <em>*</em></span><input v-model="rf.ten" placeholder="Văn thư Phòng Kỹ thuật" @input="suggestRole" /></label>
                  <label><span>Mã <em>*</em></span><input v-model="rf.ma" :disabled="rf.editing" placeholder="van_thu_phong_kt" @input="roleTouched = true" /></label>
                  <label class="full">Mô tả<input v-model="rf.mo_ta" placeholder="Vai trò này dùng để…" /></label>
                  <label class="full">Thuộc phòng ban<select v-model="rf.phong_ban"><option value="">Dùng chung toàn đơn vị</option>
                    <option v-for="d in deptTree" :key="d.ma" :value="d.ma">{{ '\u00a0\u00a0\u00a0'.repeat(d.cap) }}{{ d.ten }}</option></select></label>
                </div>
              </section>
              <section>
                <h4>Quyền chức năng <span class="muted small">· {{ rf.quyen.length }}/{{ permKeys.length }}</span></h4>
                <div v-for="g in permGroups" :key="g.ten" class="aa-pgroup">
                  <div class="aa-pgroup-h"><Icon :name="g.icon" :size="14" /><b class="grow">{{ g.ten }}</b>
                    <button class="aa-link" @click="toggleGroup(g)">{{ g.items.every((k) => rf.quyen.includes(k)) ? 'Bỏ chọn nhóm' : 'Chọn cả nhóm' }}</button></div>
                  <label v-for="k in g.items" :key="k" class="aa-perm">
                    <span class="grow">{{ meta.quyen[k] }}</span>
                    <input v-model="rf.quyen" type="checkbox" class="aa-sw" :value="k" />
                  </label>
                </div>
              </section>
              <section>
                <h4>Phạm vi đơn vị của dữ liệu</h4>
                <div class="aa-radio">
                  <label v-for="(v, k) in meta.pham_vi" :key="k" :class="{ on: rf.pham_vi === k }"><input v-model="rf.pham_vi" type="radio" :value="k" />{{ v }}</label>
                </div>
              </section>
              <section>
                <h4>Danh mục dữ liệu</h4>
                <div class="aa-cats">
                  <div><span class="muted small">Được xem</span>
                    <div class="aa-chips"><button :class="['aa-tog', { on: !rf.danh_muc.length }]" @click="rf.danh_muc = []">Mọi danh mục</button>
                      <button v-for="(v, k) in meta.danh_muc" :key="k" :class="['aa-tog', { on: rf.danh_muc.includes(k) }]" @click="toggleIn(rf.danh_muc, k)">{{ v }}</button></div></div>
                  <div><span class="muted small">Được nạp</span>
                    <div class="aa-chips"><button :class="['aa-tog', { on: !rf.nap_danh_muc.length }]" @click="rf.nap_danh_muc = []">Mọi danh mục</button>
                      <button v-for="(v, k) in meta.danh_muc" :key="k" :class="['aa-tog', { on: rf.nap_danh_muc.includes(k) }]" @click="toggleIn(rf.nap_danh_muc, k)">{{ v }}</button></div></div>
                </div>
              </section>
              <section>
                <h4>Cấp độ mật tối đa</h4>
                <div class="seg aa-seg"><button v-for="i in [0, 1, 2, 3]" :key="i" :class="{ on: rf.cap_do_toi_da === i }" @click="rf.cap_do_toi_da = i">{{ DO_MAT[i] }}</button></div>
                <p v-if="rf.cap_do_toi_da > 0 && !rf.quyen.includes('kho_mat')" class="aa-hint warn"><Icon name="alert" :size="13" /> Chỉ có hiệu lực khi vai trò có quyền “Truy cập kho dữ liệu Mật”.</p>
              </section>
            </div>
            <footer class="aa-df">
              <span class="grow" />
              <button class="btn ghost" @click="drawer = ''">Hủy</button>
              <button class="btn" :disabled="!rf.ma || !rf.ten" @click="saveRole"><Icon name="check" :size="15" /> Lưu vai trò</button>
            </footer>
          </template>

          <!-- ===================== Ngăn trượt: phòng ban ===================== -->
          <template v-if="drawer === 'pb'">
            <header class="aa-dh">
              <span class="aa-ricon lg"><Icon name="folder" :size="20" /></span>
              <div class="grow"><h3>{{ pf.editing ? pf.ten : 'Thêm phòng ban' }}</h3>
                <p class="muted small">{{ pf.ma_cha ? 'Trực thuộc ' + deptName(pf.ma_cha) : 'Cấp cao nhất' }}</p></div>
              <button class="icon-btn" title="Đóng" @click="drawer = ''"><Icon name="x" :size="18" /></button>
            </header>
            <div class="aa-db">
              <section>
                <div class="aa-fields">
                  <label class="full"><span>Tên phòng ban <em>*</em></span><input v-model="pf.ten" placeholder="Phòng Kỹ thuật" @input="suggestDept" /></label>
                  <label><span>Mã <em>*</em></span><input v-model="pf.ma" :disabled="pf.editing" placeholder="phong-ky-thuat" @input="deptTouched = true" />
                    <small class="muted">chữ thường, số, gạch nối</small></label>
                  <label>Thứ tự<input v-model.number="pf.thu_tu" type="number" /></label>
                  <label class="full">Trực thuộc<select v-model="pf.ma_cha"><option value="">(cấp cao nhất)</option>
                    <option v-for="d in deptTree.filter((x) => x.ma !== pf.ma)" :key="d.ma" :value="d.ma">{{ '\u00a0\u00a0\u00a0'.repeat(d.cap) }}{{ d.ten }}</option></select></label>
                </div>
              </section>
            </div>
            <footer class="aa-df"><span class="grow" />
              <button class="btn ghost" @click="drawer = ''">Hủy</button>
              <button class="btn" :disabled="!pf.ma || !pf.ten" @click="saveDept"><Icon name="check" :size="15" /> Lưu</button></footer>
          </template>
        </aside>
      </div>

      <!-- Mật khẩu tạm: chỉ hiện một lần -->
      <div v-if="newPw" class="modal-bg">
        <div class="modal aa-pw">
          <span class="aa-pw-ico"><Icon name="lock" :size="22" /></span>
          <h3>Mật khẩu tạm của {{ newPw.user }}</h3>
          <div class="aa-pw-code"><code>{{ newPw.pw }}</code><button class="btn ghost sm" @click="copyPw"><Icon name="copy" :size="13" /> Sao chép</button></div>
          <p class="muted small">Chỉ hiển thị một lần. Giao trực tiếp cho cán bộ; khi đăng nhập lần đầu phải đổi mật khẩu và cài OTP.</p>
          <div class="modal-actions"><button class="btn" @click="newPw = null">Đã giao, đóng</button></div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { api } from '../api'
import { auth } from '../auth'
import { copyText } from '../clipboard'
import { DO_MAT } from '../md'
import { confirmBox, toast } from '../ui'
import Icon from './Icon.vue'

// Nhóm quyền chức năng hiển thị trên ngăn vai trò (quyền mới chưa xếp nhóm → "Khác")
const GROUPS = [
  { ten: 'Sử dụng', icon: 'chat', items: ['tro_chuyen', 'ho_tro', 'tom_tat', 'soan_thao', 'tong_hop'] },
  { ten: 'Kho dữ liệu', icon: 'database', items: ['du_lieu_xem', 'du_lieu_nap', 'du_lieu_duyet', 'kho_mat', 'giam_dinh'] },
  { ten: 'Quản trị', icon: 'shield', items: ['giam_sat', 'quan_tri', 'tai_khoan'] },
]
const SHORT = { tro_chuyen: 'Trò chuyện', ho_tro: 'Hỗ trợ KT', tom_tat: 'Tóm tắt', soan_thao: 'Soạn thảo', tong_hop: 'Tổng hợp',
  du_lieu_xem: 'Xem kho', du_lieu_nap: 'Nạp', du_lieu_duyet: 'Kiểm duyệt', kho_mat: 'Kho Mật', giam_dinh: 'Giám định',
  giam_sat: 'Giám sát', quan_tri: 'Quản trị', tai_khoan: 'Tài khoản' }

const sub = ref('tk'), busy = ref(false), q = ref(''), qDept = ref(''), qRole = ref(''), qState = ref(''), edit = ref(''), newPw = ref(null)
const drawer = ref(''), showPending = ref(true), userTouched = ref(false), roleTouched = ref(false), deptTouched = ref(false)
const accounts = ref([]), pending = ref([]), depts = ref([]), roles = ref([]), meta = ref({ quyen: {}, danh_muc: {}, pham_vi: {} })
const me = computed(() => auth.user?.username)
const F0 = { username: '', ho_ten: '', email: '', phong_ban: '', vai_tro: [], cap_do: 0 }
const f = reactive({ ...F0, vai_tro: [] })
const PF0 = { ma: '', ten: '', ma_cha: '', thu_tu: 0, editing: false }
const pf = reactive({ ...PF0 })
const RF0 = { ma: '', ten: '', mo_ta: '', phong_ban: '', quyen: [], pham_vi: 'phong_ban', danh_muc: [], nap_danh_muc: [], cap_do_toi_da: 0, editing: false }
const clone = (x) => JSON.parse(JSON.stringify(x))
const rf = reactive(clone(RF0))

const permKeys = computed(() => Object.keys(meta.value.quyen || {}))
const permGroups = computed(() => {
  const known = GROUPS.flatMap((g) => g.items)
  const gs = GROUPS.map((g) => ({ ...g, items: g.items.filter((k) => k in meta.value.quyen) }))
  const other = permKeys.value.filter((k) => !known.includes(k))
  return (other.length ? [...gs, { ten: 'Khác', icon: 'grid', items: other }] : gs).filter((g) => g.items.length)
})
const capLevels = computed(() => [...Array(Math.min(3, auth.user?.clearance ?? 0) + 1).keys()])
const userOk = computed(() => /^[a-z0-9][a-z0-9._-]{2,63}$/.test(f.username))
const valid = computed(() => userOk.value && f.ho_ten.trim().length >= 2)
const roleHasMat = computed(() => f.vai_tro.some((m) => roles.value.find((r) => r.ma === m)?.quyen.includes('kho_mat')))
const effPerms = computed(() => [...new Set(f.vai_tro.flatMap((m) => roles.value.find((r) => r.ma === m)?.quyen || []))])
const groupedEff = computed(() => permGroups.value.map((g) => ({ ten: g.ten, items: g.items.filter((k) => effPerms.value.includes(k)) })).filter((g) => g.items.length))
const curAcc = computed(() => accounts.value.find((a) => a.username === edit.value))
const deptTree = computed(() => {
  const out = [], walk = (parent, cap) => depts.value.filter((d) => (d.ma_cha || '') === parent).forEach((d) => { out.push({ ...d, cap }); walk(d.ma, cap + 1) })
  walk('', 0)
  return out.concat(depts.value.filter((d) => !out.some((x) => x.ma === d.ma)).map((d) => ({ ...d, cap: 0 })))
})
const shownAcc = computed(() => {
  const s = q.value.trim().toLowerCase()
  return accounts.value.filter((a) => (!qDept.value || a.phong_ban === qDept.value) && (!qRole.value || a.vai_tro.includes(qRole.value))
    && (!qState.value || (qState.value === 'off') === !!a.khoa)
    && (!s || `${a.username} ${a.ho_ten} ${a.email}`.toLowerCase().includes(s)))
})
const deptName = (ma) => depts.value.find((d) => d.ma === ma)?.ten || ma
const roleName = (ma) => roles.value.find((r) => r.ma === ma)?.ten || ma
const shortPerm = (p) => SHORT[p] || meta.value.quyen?.[p] || p
const countIn = (ma) => accounts.value.filter((a) => a.phong_ban === ma).length
const usersOf = (ma) => accounts.value.filter((a) => a.vai_tro.includes(ma)).length
const initials = (s) => (s || '?').trim().split(/\s+/).slice(-2).map((w) => w[0]).join('').toUpperCase()
const avStyle = (s) => { let h = 0; for (const c of s || '') h = (h * 31 + c.charCodeAt(0)) % 360; return { background: `hsl(${h} 55% 46%)` } }
const toggleIn = (arr, k) => { const i = arr.indexOf(k); i < 0 ? arr.push(k) : arr.splice(i, 1) }
function toggleGroup(g) {
  const all = g.items.every((k) => rf.quyen.includes(k))
  rf.quyen = all ? rf.quyen.filter((k) => !g.items.includes(k)) : [...new Set([...rf.quyen, ...g.items])]
}
// Gợi ý mã từ tên (bỏ dấu tiếng Việt) khi người dùng chưa tự gõ mã
const slug = (s, sep) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase()
  .replace(/[^a-z0-9]+/g, sep).replace(new RegExp(`^\\${sep}+|\\${sep}+$`, 'g'), '').slice(0, 60)
function suggestUser() {
  if (edit.value || userTouched.value) return
  const w = slug(f.ho_ten, ' ').split(' ').filter(Boolean)
  f.username = w.length ? (w[w.length - 1] + w.slice(0, -1).map((x) => x[0]).join('')) : ''
}
function suggestRole() { if (!rf.editing && !roleTouched.value) rf.ma = slug(rf.ten, '_') }
function suggestDept() { if (!pf.editing && !deptTouched.value) pf.ma = slug(pf.ten, '-') }

const onKey = (e) => { if (e.key === 'Escape' && drawer.value) drawer.value = '' }
onMounted(() => { loadAll(); window.addEventListener('keydown', onKey) })
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
async function loadAll() {
  try {
    const [m, d, r, a] = await Promise.all([api.get('/admin/quyen'), api.get('/admin/phong-ban'), api.get('/admin/vai-tro'), api.get('/admin/tai-khoan')])
    meta.value = m; depts.value = d; roles.value = r; accounts.value = a.tai_khoan; pending.value = a.chua_khai_bao
  } catch (e) { toast(e.message, 'err') }
}
function openAcc(a) {
  Object.assign(f, { ...F0, ...(a || {}), vai_tro: [...(a?.vai_tro || [])] })
  edit.value = a?.username || ''; userTouched.value = !!a; drawer.value = 'tk'
}
function declare(u) { openAcc(); Object.assign(f, { username: u.username, ho_ten: u.ho_ten || u.username, email: u.email || '' }); userTouched.value = true }
function openRole(r) { Object.assign(rf, r ? { ...clone(r), editing: true } : clone(RF0)); roleTouched.value = !!r; drawer.value = 'vt' }
function openDept(d, parent = '') { Object.assign(pf, d ? { ...d, editing: true } : { ...PF0, ma_cha: parent }); deptTouched.value = !!d; drawer.value = 'pb' }

async function saveAcc() {
  busy.value = true
  try {
    if (edit.value) {
      const { ho_ten, email, phong_ban, vai_tro, cap_do } = f
      await api.put('/admin/tai-khoan/' + edit.value, { ho_ten, email, phong_ban, vai_tro, cap_do })
      toast('Đã lưu tài khoản.')
    } else {
      const r = await api.post('/admin/tai-khoan', { ...f, username: f.username.trim(), ho_ten: f.ho_ten.trim() })
      if (r.mat_khau_tam) newPw.value = { user: f.username, pw: r.mat_khau_tam }
      toast(r.ghi_chu || 'Đã tạo tài khoản.')
    }
    drawer.value = ''; loadAll()
  } catch (e) { toast(e.message, 'err') } finally { busy.value = false }
}
async function lock(a) {
  if (!a || !(await confirmBox(`${a.khoa ? 'Mở khóa' : 'Khóa'} tài khoản ${a.username}?`, { ok: a.khoa ? 'Mở khóa' : 'Khóa', danger: !a.khoa }))) return
  try { await api.post(`/admin/tai-khoan/${a.username}/khoa${a.khoa ? '?mo=true' : ''}`); toast(a.khoa ? 'Đã mở khóa.' : 'Đã khóa tài khoản.'); await loadAll() } catch (e) { toast(e.message, 'err') }
}
async function resetPw(a) {
  if (!a || !(await confirmBox(`Đặt lại mật khẩu cho ${a.username}? Cán bộ phải đổi mật khẩu khi đăng nhập.`, { ok: 'Đặt lại' }))) return
  try { const r = await api.post(`/admin/tai-khoan/${a.username}/mat-khau`); newPw.value = { user: a.username, pw: r.mat_khau_tam } } catch (e) { toast(e.message, 'err') }
}
async function del(a) {
  if (!(await confirmBox(`Xóa khai báo tài khoản ${a.username}? Người dùng Keycloak bị vô hiệu hóa (khôi phục bằng khai báo lại).`, { ok: 'Xóa', danger: true }))) return
  try { await api.del('/admin/tai-khoan/' + a.username); loadAll() } catch (e) { toast(e.message, 'err') }
}
async function copyPw() { toast((await copyText(newPw.value.pw)) ? 'Đã sao chép.' : 'Không sao chép được.') }
async function saveDept() {
  try { const { ma, ten, ma_cha, thu_tu } = pf; await api.post('/admin/phong-ban', { ma, ten, ma_cha, thu_tu }); drawer.value = ''; toast('Đã lưu phòng ban.'); loadAll() } catch (e) { toast(e.message, 'err') }
}
async function delDept(d) {
  if (!(await confirmBox(`Xóa phòng ban ${d.ten}?`, { ok: 'Xóa', danger: true }))) return
  try { await api.del('/admin/phong-ban/' + d.ma); loadAll() } catch (e) { toast(e.message, 'err') }
}
async function saveRole() {
  try { const { editing, he_thong, ...body } = rf; await api.post('/admin/vai-tro', body); drawer.value = ''; toast('Đã lưu vai trò.'); loadAll() } catch (e) { toast(e.message, 'err') } // eslint-disable-line no-unused-vars
}
async function delRole(r) {
  if (!(await confirmBox(`Xóa vai trò ${r.ten}?`, { ok: 'Xóa', danger: true }))) return
  try { await api.del('/admin/vai-tro/' + r.ma); loadAll() } catch (e) { toast(e.message, 'err') }
}
</script>

<style scoped>
.aa-head { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap; margin-bottom: 1rem }
.aa-head .seg button { display: inline-flex; align-items: center; gap: .35rem; padding: .4rem .8rem }
.aa-intro { margin: -.2rem 0 .9rem }

/* thống kê nhanh – bấm để lọc */
.aa-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: .7rem; margin-bottom: .9rem }
.aa-stat { display: flex; flex-direction: column; align-items: flex-start; gap: .1rem; padding: .75rem 1rem; border: 1px solid var(--line);
  background: var(--surface); border-radius: var(--r); cursor: pointer; font: .82rem var(--font); color: var(--muted); text-align: left; transition: border-color .15s, box-shadow .15s }
.aa-stat:hover { box-shadow: var(--shadow) } .aa-stat.on { border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft) }
.aa-stat-v { font-size: 1.55rem; font-weight: 650; color: var(--text); line-height: 1.1 }
.aa-stat.ok .aa-stat-v { color: var(--ok) } .aa-stat.err .aa-stat-v { color: var(--err) } .aa-stat.warn .aa-stat-v { color: var(--warn) }

.aa-callout { display: flex; gap: .75rem; padding: .9rem 1rem; border: 1px solid var(--gold-line); background: var(--gold-soft); border-radius: var(--r); margin-bottom: .9rem; color: var(--text) }
.aa-callout > svg { color: var(--gold); flex: none; margin-top: .1rem } .aa-callout p { margin: .15rem 0 .5rem }
.aa-pending { display: flex; flex-wrap: wrap; gap: .4rem }
.aa-pchip { display: inline-flex; align-items: center; gap: .4rem; padding: .2rem .6rem .2rem .25rem; border: 1px solid var(--line-2); background: var(--surface);
  border-radius: 99px; font: .84rem var(--font); color: var(--text); cursor: pointer } .aa-pchip:hover { border-color: var(--brand); color: var(--brand) }

/* danh sách tài khoản */
.aa-list { padding: 0; overflow: hidden; container-type: inline-size }
.aa-toolbar { display: flex; gap: .6rem; padding: .8rem 1rem; border-bottom: 1px solid var(--line); flex-wrap: wrap }
.aa-toolbar select { max-width: 220px }
.aa-search { flex: 1; min-width: 220px; display: flex; align-items: center; gap: .5rem; border: 1px solid var(--line-2); border-radius: var(--r-sm); padding: 0 .65rem; background: var(--surface); color: var(--muted) }
.aa-search:focus-within { border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft) }
.aa-search input { border: 0; outline: 0; box-shadow: none; padding: .48rem 0; flex: 1; background: transparent; min-width: 0 }
.aa-table { display: grid }
.aa-tr { display: grid; grid-template-columns: minmax(200px, 2.2fr) minmax(110px, 1.2fr) minmax(150px, 1.8fr) 90px 130px 120px; gap: .8rem; align-items: center;
  padding: .65rem 1rem; border-bottom: 1px solid var(--line); cursor: pointer; transition: background .12s }
.aa-tr:hover { background: var(--surface-2) } .aa-tr:last-child { border-bottom: 0 } .aa-tr.off { opacity: .6 }
.aa-th { cursor: default; background: var(--surface-2); font-size: .74rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); font-weight: 600; padding-top: .5rem; padding-bottom: .5rem }
.aa-th:hover { background: var(--surface-2) }
.aa-who { display: flex; align-items: center; gap: .65rem; min-width: 0 } .aa-who-t { display: grid; min-width: 0 }
.aa-av { width: 36px; height: 36px; border-radius: 50%; display: inline-grid; place-items: center; color: #fff; font-weight: 650; font-size: .82rem; flex: none; letter-spacing: .02em }
.aa-av.sm { width: 24px; height: 24px; font-size: .66rem } .aa-av.lg { width: 48px; height: 48px; font-size: 1.05rem }
.aa-chips { display: flex; flex-wrap: wrap; gap: .3rem; min-width: 0 }
.aa-role { font-size: .74rem; padding: .12rem .55rem; border-radius: 99px; background: var(--brand-soft); color: var(--brand); white-space: nowrap; font-weight: 500 }
.aa-role.soft { background: var(--surface-3); color: var(--text) } .aa-role.more { background: var(--surface-3); color: var(--muted) }
.aa-mat { font-size: .74rem; padding: .12rem .5rem; border-radius: 6px; background: var(--surface-3); color: var(--muted); white-space: nowrap }
.aa-mat.m1, .aa-mat.m2, .aa-mat.m3 { background: var(--err-soft); color: var(--err); font-weight: 600 }
.aa-status { display: inline-flex; align-items: center; gap: .35rem; font-size: .82rem; font-weight: 500 }
.aa-status i { width: 8px; height: 8px; border-radius: 50% } .aa-status.on { color: var(--ok) } .aa-status.on i { background: var(--ok); box-shadow: 0 0 0 3px var(--ok-soft) }
.aa-status.off { color: var(--err) } .aa-status.off i { background: var(--err) }
.aa-nokc { display: block }
.aa-acts { display: flex; justify-content: flex-end; gap: .15rem; opacity: .55; transition: opacity .12s } .aa-tr:hover .aa-acts { opacity: 1 }
.icon-btn.danger:hover { color: var(--err); background: var(--err-soft) }
.empty svg { color: var(--faint) } .empty p { margin: .5rem 0 .8rem }

/* vai trò */
.aa-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: .9rem }
.aa-rcard { margin: 0; display: flex; flex-direction: column; gap: .55rem; cursor: pointer; transition: border-color .15s, box-shadow .15s, transform .15s }
.aa-rcard:hover { border-color: var(--line-2); box-shadow: var(--shadow-lg); transform: translateY(-1px) }
.aa-rcard-h { display: flex; align-items: center; gap: .65rem }
.aa-ricon { width: 36px; height: 36px; border-radius: 10px; display: inline-grid; place-items: center; background: var(--brand-soft); color: var(--brand); flex: none }
.aa-ricon.lg { width: 48px; height: 48px; border-radius: 12px }
.aa-rdesc { margin: 0; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 2.5em }
.aa-rmeta { display: flex; flex-wrap: wrap; gap: .3rem .8rem; color: var(--muted) } .aa-rmeta span { display: inline-flex; align-items: center; gap: .25rem }
.aa-pbar { height: 4px; border-radius: 4px; background: var(--surface-3); overflow: hidden } .aa-pbar i { display: block; height: 100%; background: var(--brand); border-radius: 4px }
.aa-rfoot { display: flex; align-items: center; gap: .3rem; border-top: 1px solid var(--line); padding-top: .55rem; margin-top: auto }

/* phòng ban */
.aa-tree { padding: .4rem 0 }
.aa-node { display: flex; align-items: center; gap: .5rem; padding: .5rem 1rem .5rem calc(1rem + var(--lv) * 1.6rem); border-bottom: 1px solid var(--line); position: relative }
.aa-node:last-child { border-bottom: 0 } .aa-node:hover { background: var(--surface-2) }
.aa-node::before { content: ''; position: absolute; left: calc(.4rem + var(--lv) * 1.6rem); top: 0; bottom: 50%; width: .8rem; border-left: 1px solid var(--line-2); border-bottom: 1px solid var(--line-2); border-bottom-left-radius: 6px; display: var(--tree-line, block) }
.aa-node[style*="--lv: 0"]::before { display: none }
.aa-node-ico { width: 30px; height: 30px; border-radius: 8px; display: inline-grid; place-items: center; background: var(--gold-soft); color: var(--gold); flex: none }
.aa-code { font: .74rem var(--mono); color: var(--muted); background: var(--surface-2); padding: .05rem .35rem; border-radius: 5px; margin-left: .3rem }
.aa-count { display: inline-flex; align-items: center; gap: .25rem; font-size: .8rem; color: var(--muted); margin-right: .4rem }

/* ngăn trượt */
.aa-scrim { position: fixed; inset: 0; background: rgba(15, 10, 8, .42); z-index: 60; display: flex; justify-content: flex-end; animation: aa-fade .15s }
.aa-drawer { width: 560px; max-width: 100%; height: 100%; background: var(--surface); box-shadow: var(--shadow-lg); display: flex; flex-direction: column; animation: aa-slide .22s ease-out }
@keyframes aa-slide { from { transform: translateX(40px); opacity: .4 } } @keyframes aa-fade { from { opacity: 0 } }
.aa-dh { display: flex; align-items: center; gap: .8rem; padding: 1.1rem 1.3rem; border-bottom: 1px solid var(--line) }
.aa-dh h3 { margin: 0; font-size: 1.12rem } .aa-dh p { margin: .1rem 0 0 }
.aa-db { flex: 1; overflow-y: auto; padding: .4rem 1.3rem 1.2rem }
.aa-db section { padding: .9rem 0; border-bottom: 1px solid var(--line) } .aa-db section:last-child { border-bottom: 0 }
.aa-db h4 { margin: 0 0 .6rem; font-size: .9rem }
.aa-df { display: flex; align-items: center; gap: .5rem; padding: .85rem 1.3rem; border-top: 1px solid var(--line); background: var(--surface-2) }
.aa-fields { display: grid; grid-template-columns: 1fr 1fr; gap: .7rem .8rem }
.aa-fields label { display: grid; gap: .3rem; font-size: .84rem; color: var(--muted); font-weight: 500 }
.aa-fields label.full { grid-column: 1 / -1 } .aa-fields em { color: var(--brand); font-style: normal }
.aa-fields input, .aa-fields select { color: var(--text); font-weight: 400 } .aa-fields small { font-weight: 400 }
.aa-pick { display: grid; gap: .45rem }
.aa-pick-i { display: flex; align-items: center; gap: .7rem; padding: .6rem .75rem; border: 1px solid var(--line); border-radius: var(--r-sm); cursor: pointer; transition: border-color .12s, background .12s }
.aa-pick-i:hover { border-color: var(--line-2) } .aa-pick-i.on { border-color: var(--brand); background: var(--brand-soft) }
.aa-pick-i input { position: absolute; opacity: 0; pointer-events: none }
.aa-pick-i .grow { display: grid; min-width: 0 }
.aa-check { width: 20px; height: 20px; border-radius: 6px; border: 1.5px solid var(--line-2); display: inline-grid; place-items: center; color: transparent; flex: none; background: var(--surface) }
.aa-pick-i.on .aa-check { background: var(--brand); border-color: var(--brand); color: #fff }
.aa-seg { display: flex; width: 100% } .aa-seg button { padding: .42rem .5rem }
.aa-hint { display: flex; align-items: center; gap: .35rem; font-size: .82rem; margin: .5rem 0 0 } .aa-hint.warn { color: var(--warn) }
.aa-eff { background: var(--surface-2); border-radius: var(--r-sm); padding: .8rem .9rem !important; margin-top: .9rem; border: 0 !important }
.aa-effg { display: grid; gap: .45rem } .aa-effg .aa-chips { margin-top: .2rem }
.aa-pgroup { border: 1px solid var(--line); border-radius: var(--r-sm); margin-bottom: .6rem; overflow: hidden }
.aa-pgroup-h { display: flex; align-items: center; gap: .45rem; padding: .5rem .75rem; background: var(--surface-2); font-size: .86rem }
.aa-link { border: 0; background: none; color: var(--brand); font: 500 .8rem var(--font); cursor: pointer; padding: 0 } .aa-link:hover { text-decoration: underline }
.aa-perm { display: flex; align-items: center; gap: .6rem; padding: .5rem .75rem; border-top: 1px solid var(--line); font-size: .88rem; cursor: pointer }
.aa-perm:hover { background: var(--surface-2) }
/* công tắc */
.aa-sw { appearance: none; -webkit-appearance: none; width: 36px; height: 20px; border-radius: 99px; background: var(--line-2); position: relative; cursor: pointer; flex: none; margin: 0; transition: background .15s; border: 0; padding: 0 }
.aa-sw::after { content: ''; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0, 0, 0, .25); transition: transform .15s }
.aa-sw:checked { background: var(--brand) } .aa-sw:checked::after { transform: translateX(16px) }
.aa-sw:focus-visible { outline: 2px solid var(--brand); outline-offset: 2px }
.aa-radio { display: grid; gap: .4rem }
.aa-radio label { display: flex; align-items: center; gap: .55rem; padding: .55rem .75rem; border: 1px solid var(--line); border-radius: var(--r-sm); cursor: pointer; font-size: .88rem }
.aa-radio label.on { border-color: var(--brand); background: var(--brand-soft) } .aa-radio input { accent-color: var(--brand); margin: 0 }
.aa-cats { display: grid; gap: .7rem } .aa-cats .aa-chips { margin-top: .3rem }
.aa-tog { border: 1px solid var(--line-2); background: var(--surface); color: var(--text); border-radius: 99px; padding: .22rem .7rem; font: .82rem var(--font); cursor: pointer }
.aa-tog:hover { border-color: var(--brand) } .aa-tog.on { background: var(--brand); border-color: var(--brand); color: #fff }

/* mật khẩu tạm */
.aa-pw { text-align: center } .aa-pw h3 { margin: .5rem 0 .8rem }
.aa-pw-ico { width: 48px; height: 48px; border-radius: 50%; display: inline-grid; place-items: center; background: var(--gold-soft); color: var(--gold) }
.aa-pw-code { display: flex; align-items: center; justify-content: center; gap: .6rem; padding: .7rem; background: var(--surface-2); border-radius: var(--r-sm); margin-bottom: .7rem }
.aa-pw-code code { font: 600 1.15rem var(--mono); letter-spacing: .04em }
.aa-pw .modal-actions { justify-content: center }

@container (max-width: 980px) {
  .aa-th { display: none }
  .aa-tr { grid-template-columns: 1fr auto; grid-template-areas: 'who acts' 'dept st' 'roles mat'; row-gap: .4rem }
  .aa-tr > :nth-child(1) { grid-area: who } .aa-tr > :nth-child(2) { grid-area: dept } .aa-tr > :nth-child(3) { grid-area: roles }
  .aa-tr > :nth-child(4) { grid-area: mat; justify-self: end } .aa-tr > :nth-child(5) { grid-area: st; justify-self: end } .aa-tr > :nth-child(6) { grid-area: acts }
  .aa-acts { opacity: 1 }
}
@media (max-width: 560px) { .aa-fields { grid-template-columns: 1fr } .aa-toolbar select { max-width: none; flex: 1 } }
</style>
