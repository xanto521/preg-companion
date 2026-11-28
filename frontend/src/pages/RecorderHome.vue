<script setup>
import TipHost from '../components/TipHost.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { showTip, showValidationTip } from '../tips'
import { api } from '../api/recorder'
import AppointmentJournal from '../components/AppointmentJournal.vue'
import AppBrand from '../components/AppBrand.vue'
import CheckupForm from '../components/CheckupForm.vue'
import DailyJournal from '../components/DailyJournal.vue'
import JournalCalendar from '../components/JournalCalendar.vue'
import LabReports from '../components/LabReports.vue'
import MealPlans from '../components/MealPlans.vue'
import MilestoneSettings from '../components/MilestoneSettings.vue'
import NotesQuestions from '../components/NotesQuestions.vue'
import PregnancyForm from '../components/PregnancyForm.vue'
import RecorderTrends from '../components/RecorderTrends.vue'
import ShareLinks from '../components/ShareLinks.vue'
import RecordingShortcuts from '../components/RecordingShortcuts.vue'
import SupplementJournal from '../components/SupplementJournal.vue'
import { displayTime, gestationLabel, sources } from '../components/pregnancy'

const session = ref(null)
const snapshot = ref(null)
const records = ref([])
const appointments = ref([])
const labReports = ref([])
const labTotal = ref(0)
const labInitial = ref('list')
const options = ref([])
const setupToken = ref('')
const username = ref(readStoredUsername())
const password = ref('')
const confirmPassword = ref('')
const passwordMin = 6
const view = ref('home')
const selected = ref(null)
const calendarDay = ref('')
const calendarFilter = ref('all')
const calendarDestination = ref(null)
const recipeDate = ref('')
const recipeMeal = ref(null)
const busy = ref(true)
const page = ref(null)
const isSetup = computed(() => Boolean(session.value && !session.value.configured))
const usesSetupToken = computed(() => Boolean(isSetup.value && setupToken.value))
const pregnancy = computed(() => snapshot.value?.pregnancy)
function recentNames(items, field) {
  return [...new Set([...items]
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at) || b.id - a.id)
    .map(item => item[field]?.trim())
    .filter(Boolean))]
}

const hospitals = computed(() => recentNames([...records.value, ...appointments.value], 'hospital'))
const doctors = computed(() => recentNames(records.value, 'doctor'))
const labAttention = computed(() => labReports.value[0]?.attention_count || 0)
const upcomingAppointments = computed(() =>
  appointments.value.filter(record => record.day >= snapshot.value?.today),
)
const countdown = computed(() => {
  const days = pregnancy.value.days_until_due
  if (days === 0) return '今天是预产期'
  return days > 0 ? `距预产期还有 ${days} 天` : `已过预产期 ${-days} 天`
})

function readStoredUsername() {
  try {
    return localStorage.getItem('preg.username') || ''
  } catch {
    return ''
  }
}

function rememberUsername(name) {
  try {
    localStorage.setItem('preg.username', name)
  } catch {}
}

function readSetupLink() {
  const token = new URLSearchParams(window.location.hash.slice(1)).get('setup')
  if (!token) return
  setupToken.value = token
  window.history.replaceState(null, '', window.location.pathname + window.location.search)
}

async function changeView(target) {
  view.value = target
  await nextTick()
  window.scrollTo(0, 0)
  page.value?.focus({ preventScroll: true })
}

function goHome() {
  if (view.value === 'home') {
    window.scrollTo({ top: 0, behavior: 'smooth' })
    return
  }
  changeView('home')
}

function fail(problem) {
  if (problem.status === 401 && session.value?.authenticated) {
    session.value = { authenticated: false, configured: true }
    snapshot.value = null
    records.value = []
    appointments.value = []
    labReports.value = []
    labTotal.value = 0
    selected.value = null
    calendarDestination.value = null
    view.value = 'home'
    showTip('登录已过期，请重新登录。', 'error')
    return
  }
  showTip(problem.message, 'error')
}

function showCalendar() {
  if (!calendarDay.value) calendarDay.value = snapshot.value.today
  calendarDestination.value = null
  changeView('calendar')
}

function returnFromEntry() {
  const destination = calendarDestination.value ? 'calendar' : 'home'
  calendarDestination.value = null
  return changeView(destination)
}

function openCalendarEntry(entry, day) {
  calendarDestination.value = { ...entry, day }
  if (entry.target === 'appointments') return openAppointments()
  if (entry.target === 'checkup') return openCheckup(entry.record_id)
  return changeView(entry.target)
}

async function loadDashboard() {
  const [current, checkups, definitions, scheduled, labs] = await Promise.all([
    api('/pregnancy'), api('/checkups'), api('/metrics/definitions'), api('/appointments'),
    api('/lab-reports?limit=3'),
  ])
  snapshot.value = current
  records.value = checkups
  appointments.value = scheduled
  options.value = definitions
  labReports.value = labs.items
  labTotal.value = labs.total
}

async function load() {
  busy.value = true
  try {
    session.value = await api('/auth/session')
    if (session.value.authenticated) await loadDashboard()
  } catch (problem) {
    fail(problem)
  } finally {
    busy.value = false
  }
}

async function authenticate() {
  if (isSetup.value && password.value !== confirmPassword.value) {
    showTip('两次输入的口令不一致。', 'error')
    return
  }
  const account = username.value.trim()
  if (!account) {
    showTip('请填写账号。', 'error')
    return
  }
  const creating = isSetup.value
  busy.value = true
  try {
    const endpoint = creating ? (usesSetupToken.value ? '/auth/setup' : '/auth/register') : '/auth/login'
    const data = creating
      ? { username: account, password: password.value, ...(usesSetupToken.value ? { token: setupToken.value } : {}) }
      : { username: account, password: password.value }
    session.value = await api(endpoint, { method: 'POST', data })
    rememberUsername(account)
    setupToken.value = ''
    password.value = ''
    confirmPassword.value = ''
    await loadDashboard()
    await changeView('home')
    showTip(creating ? '账号已创建。' : '已登录。', 'success')
  } catch (problem) {
    fail(problem)
  } finally {
    busy.value = false
  }
}

async function logout() {
  if (view.value !== 'home') return
  busy.value = true
  try {
    await api('/auth/logout', { method: 'POST' })
    session.value = { authenticated: false, configured: true }
    snapshot.value = null
    records.value = []
    appointments.value = []
    labReports.value = []
    labTotal.value = 0
    selected.value = null
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith('preg.checkup.') || key.startsWith('preg.daily.') || key === 'preg.meal-plans') {
          sessionStorage.removeItem(key)
        }
      }
    } catch {}
    showTip('已退出登录。', 'success')
  } catch (problem) {
    fail(problem)
  } finally {
    busy.value = false
  }
}

async function openCheckup(id = null) {
  busy.value = true
  try {
    selected.value = id ? await api(`/checkups/${id}`) : null
    await changeView('checkup')
  } catch (problem) {
    fail(problem)
  } finally {
    busy.value = false
  }
}

function openLabs(initial = 'list') {
  labInitial.value = initial
  return changeView('labs')
}

function closeLabs() {
  labInitial.value = 'list'
  return changeView('home')
}

async function openAppointments() {
  busy.value = true
  try {
    appointments.value = await api('/appointments')
    await changeView('appointments')
  } catch (problem) {
    calendarDestination.value = null
    fail(problem)
  } finally {
    busy.value = false
  }
}

function appointmentChanged(record) {
  const next = appointments.value.filter(item => item.id !== record.id)
  if (!record.removed) next.push(record)
  appointments.value = next.sort((a, b) => a.day.localeCompare(b.day)
    || (a.time || '').localeCompare(b.time || '') || a.id - b.id)
}

async function closeEditor() {
  await returnFromEntry()
  busy.value = true
  try {
    await loadDashboard()
  } catch (problem) {
    fail(problem)
  } finally {
    busy.value = false
  }
}

function pregnancySaved(updated) {
  snapshot.value = updated
  showTip('已保存预产期', 'success')
  returnFromEntry()
}

function checkupSaved(message) {
  showTip(message, 'success')
  closeEditor()
}

function openRecipeDraft({ date, kind, text }) {
  recipeDate.value = date
  recipeMeal.value = { kind, text }
  changeView('recipe-daily')
}

function closeDaily() {
  if (view.value !== 'recipe-daily') return returnFromEntry()
  recipeMeal.value = null
  return changeView('recipes')
}

onMounted(() => {
  readSetupLink()
  window.addEventListener('hashchange', readSetupLink)
  load()
})
onBeforeUnmount(() => window.removeEventListener('hashchange', readSetupLink))
</script>

<template>
  <main ref="page" class="recorder-shell" tabindex="-1" @invalid.capture="showValidationTip">
    <header class="app-header">
      <AppBrand :clickable="Boolean(session?.authenticated)" @home="goHome" />
      <div v-if="session?.authenticated && view === 'home'" class="settings-controls">
        <button class="button-text" type="button" :disabled="busy" @click="changeView('milestones')">里程碑与日历</button>
        <button class="button-text" type="button" :disabled="busy" @click="changeView('share')">家人分享</button>
        <button class="button-text" type="button" :disabled="busy" @click="logout">退出登录</button>
      </div>
    </header>

    <section v-if="!session" class="auth-panel panel">
      <h1>{{ busy ? '正在连接…' : '暂时无法连接' }}</h1>
      <button v-if="!busy" class="button-secondary" type="button" @click="load">重试</button>
    </section>

    <section v-else-if="!session.authenticated" class="auth-panel panel">
      <h1>{{ isSetup ? '创建记录者账号' : '记录者登录' }}</h1>
      <form class="fields" @submit.prevent="authenticate">
        <label class="field">
          <span>账号</span>
          <input v-model="username" type="text" name="username" autocomplete="username" maxlength="64" required>
        </label>
        <label class="field">
          <span>口令 <small v-if="isSetup">至少 {{ passwordMin }} 个字符</small></span>
          <input v-model="password" type="password" name="password" :autocomplete="isSetup ? 'new-password' : 'current-password'"
            :minlength="isSetup ? passwordMin : 1" maxlength="128" required>
        </label>
        <label v-if="isSetup" class="field">
          <span>再输入一次口令</span>
          <input v-model="confirmPassword" type="password" name="confirm-password" autocomplete="new-password" :minlength="passwordMin" maxlength="128" required>
        </label>
        <p v-if="isSetup" class="auth-note">第一次使用：设定账号和口令，之后用它登录。账号会记住在这台设备上。</p>
        <button class="button-primary" type="submit" :disabled="busy">
          {{ busy ? '请稍候…' : isSetup ? '创建并登录' : '登录' }}
        </button>
      </form>
    </section>

    <template v-else>
      <div v-if="!snapshot" class="panel fields">
        <p v-if="busy">正在读取记录…</p>
        <button v-if="!busy" class="button-secondary" type="button" @click="load">重试</button>
      </div>

      <JournalCalendar v-else-if="view === 'calendar'" v-model:day="calendarDay" v-model:filter="calendarFilter"
        :today="snapshot.today" @open="openCalendarEntry" @close="changeView('home')" @failed="fail" />
      <MealPlans v-else-if="view === 'recipes'" @close="changeView('home')" @use-meal="openRecipeDraft" @failed="fail" />
      <PregnancyForm v-else-if="view === 'pregnancy'" :snapshot="snapshot"
        @saved="pregnancySaved" @close="returnFromEntry" @failed="fail" />
      <MilestoneSettings v-else-if="view === 'milestones'" :initial-rule-id="calendarDestination?.record_id"
        @close="returnFromEntry" @failed="fail" />
      <RecorderTrends v-else-if="view === 'trends'" @close="changeView('home')" @failed="fail" />
      <template v-else-if="view === 'share'">
        <div class="page-heading">
          <h1>家人分享</h1>
          <button class="button-text" type="button" @click="changeView('home')">返回</button>
        </div>
        <ShareLinks scope="view" @failed="fail" />
      </template>
      <DailyJournal v-else-if="view === 'daily' || view === 'symptoms' || view === 'recipe-daily'"
        :today="view === 'recipe-daily' ? recipeDate : calendarDestination?.day || snapshot.today"
        :focus-symptoms="view === 'symptoms'" :recipe-meal="view === 'recipe-daily' ? recipeMeal : null"
        @meal-handled="recipeMeal = null" @close="closeDaily" @failed="fail" />
      <SupplementJournal v-else-if="view === 'supplements'" :today="calendarDestination?.day || snapshot.today"
        :initial-plan-id="calendarDestination?.record_id" @close="returnFromEntry" @failed="fail" />
      <NotesQuestions v-else-if="view === 'notes' || view === 'questions'" :key="view" :section="view"
        :today="calendarDestination?.day || snapshot.today" :checkups="records"
        :initial-note-id="calendarDestination?.record_id" :new-note="calendarDestination?.target === 'notes' && !calendarDestination.record_id"
        @close="returnFromEntry" @switch="changeView" @failed="fail" />
      <AppointmentJournal v-else-if="view === 'appointments'" :records="appointments" :today="snapshot.today"
        :hospitals="hospitals" :initial-id="calendarDestination?.record_id" @close="returnFromEntry" @changed="appointmentChanged" @failed="fail" />
      <LabReports v-else-if="view === 'labs'" :key="labInitial" :initial="labInitial" :snapshot="snapshot"
        @close="closeLabs" @failed="fail" />
      <CheckupForm v-else-if="view === 'checkup'" :record="selected" :snapshot="snapshot"
        :options="options" :hospitals="hospitals" :doctors="doctors" :previous="records[0]" @saved="checkupSaved" @close="closeEditor" @failed="fail" />

      <template v-else>
        <div class="page-heading">
          <h1>今天</h1>
          <div class="settings-controls">
            <time :datetime="snapshot.today">{{ snapshot.today }}</time>
            <button class="button-secondary" type="button" :disabled="busy" @click="showCalendar">日历</button>
          </div>
        </div>
        <div class="home-cards">
          <section v-if="pregnancy" class="pregnancy-card">
            <div class="section-heading">
              <h2>当前孕周</h2>
              <button class="button-on-primary" type="button" @click="changeView('pregnancy')">预产期设置</button>
            </div>
            <p class="week-number">{{ gestationLabel(pregnancy.ga_days) }}</p>
            <p>{{ countdown }}</p>
            <p class="due-caption">预产期 {{ pregnancy.edd_date }} · {{ sources[pregnancy.edd_source] || pregnancy.edd_source }}</p>
          </section>
          <section v-else class="panel fields">
            <h2>设置预产期</h2>
            <button class="button-text settings-action" type="button" @click="showTip('填入预产期后，就能查看当前孕周并录入产检。')">预产期说明</button>
            <button class="button-primary" type="button" @click="changeView('pregnancy')">设置预产期</button>
          </section>
          <section class="appointment-card panel">
            <div class="section-heading">
              <h2>产检预约</h2>
              <button class="button-secondary" type="button" :disabled="busy" @click="openAppointments">管理预约</button>
            </div>
            <p v-if="!upcomingAppointments.length">近期没有预约。</p>
            <ul v-else class="appointment-preview">
              <li v-for="record in upcomingAppointments.slice(0, 3)" :key="record.id">
                <strong>{{ record.day }} {{ displayTime(record.time) }}</strong>
                <small>{{ [record.title, record.hospital].filter(Boolean).join(' · ') || '产检预约' }}</small>
              </li>
            </ul>
            <p v-if="upcomingAppointments.length > 3">共 {{ upcomingAppointments.length }} 项即将到来的预约</p>
          </section>
        </div>

        <RecordingShortcuts :today="snapshot.today" @navigate="changeView" @failed="fail" />

        <section class="checkup-section">
          <div class="section-heading">
            <h2>检查报告</h2>
            <div class="settings-controls">
              <button class="button-text" type="button" :disabled="busy" @click="openLabs()">时间线与日历</button>
              <button class="button-primary" type="button" :disabled="busy" @click="openLabs('import')">导入检查单</button>
            </div>
          </div>
          <button class="record-button panel" type="button" :disabled="busy" @click="openLabs()">
            <span>
              <strong>{{ labTotal ? `${labTotal} 份检验报告` : '还没有检验报告' }}</strong>
              <small>{{ labTotal
                ? `${labReports[0].report_date} · ${labReports[0].hospital || '未填写医院'}`
                : '上传检查单照片和解析结果，按项目、医院、医生查找' }}</small>
            </span>
            <span v-if="labAttention" class="lab-state" data-flag="attention">
              <i aria-hidden="true"></i>最近需关注 {{ labAttention }} 项
            </span>
          </button>
        </section>

        <section class="checkup-section">
          <div class="section-heading">
            <h2>产检记录</h2>
            <div class="settings-controls">
              <button class="button-text" type="button" :disabled="busy" @click="changeView('trends')">指标趋势</button>
              <button v-if="pregnancy" class="button-primary" type="button" :disabled="busy" @click="openCheckup()">录入产检</button>
            </div>
          </div>
          <p v-if="!records.length" class="panel empty-records">还没有产检记录。</p>
          <ul v-else class="record-list">
            <li v-for="record in records" :key="record.id">
              <button class="record-button panel" type="button" :disabled="busy" @click="openCheckup(record.id)">
                <span><strong>{{ record.visit_date }}</strong><small>{{ [record.hospital, record.doctor].filter(Boolean).join(' · ') || '产检记录' }}</small></span>
                <span class="record-age">{{ gestationLabel(record.ga_days) }}</span>
              </button>
            </li>
          </ul>
        </section>
      </template>
    </template>
  </main>
  <TipHost />
</template>
