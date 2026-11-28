<script setup>
import { computed, onMounted, ref } from 'vue'
import { api } from '../api/recorder'
import { showTip } from '../tips'
import LabReportCard from './LabReportCard.vue'
import LabReportImport from './LabReportImport.vue'
import { gestationLabel } from './pregnancy'
import {
  addMonths, daysAgo, fullDate, monthDays, monthTitle, shortDate, weekdayLabel,
} from './lab'

const props = defineProps({
  snapshot: { type: Object, required: true },
  initial: { type: String, default: 'list' },
})
const emit = defineEmits(['close', 'failed'])

const view = ref(props.initial === 'import' ? 'import' : 'list')
const mode = ref('timeline')
const items = ref([])
const total = ref(0)
const facets = ref({ hospitals: [], doctors: [], items: [], report_types: [] })
const loading = ref(true)
const error = ref('')
const showFilters = ref(false)
const showAllItems = ref(false)
const calendarMonth = ref(props.snapshot.today.slice(0, 7))
const selectedDay = ref(props.snapshot.today)
const calendarReady = ref(false)
const manualMonth = ref(false)
let requestId = 0

const presets = [
  { value: 'all', label: '全部' },
  { value: '3m', label: '近 3 个月' },
  { value: '1y', label: '近 1 年' },
  { value: 'year', label: '今年' },
  { value: 'custom', label: '自定义' },
]
const filterKeys = { items: 'item', hospitals: 'hospital', doctors: 'doctor', types: 'report_type' }
const week = ['一', '二', '三', '四', '五', '六', '日']
const filters = ref({
  range: 'all', from: '', to: '', items: [], hospitals: [], doctors: [], types: [], q: '',
})

function bounds() {
  const today = props.snapshot.today
  if (filters.value.range === '3m') return { from: daysAgo(today, 92) }
  if (filters.value.range === '1y') return { from: daysAgo(today, 365) }
  if (filters.value.range === 'year') return { from: `${today.slice(0, 4)}-01-01` }
  if (filters.value.range === 'custom') return { from: filters.value.from, to: filters.value.to }
  return {}
}

function queryString(scope) {
  const params = new URLSearchParams()
  const { from, to } = bounds()
  if (from) params.set('date_from', from)
  if (to) params.set('date_to', to)
  if (scope === 'list') {
    for (const [key, param] of Object.entries(filterKeys)) {
      for (const value of filters.value[key]) params.append(param, value)
    }
    const keyword = filters.value.q.trim()
    if (keyword) params.set('q', keyword)
    params.set('limit', '500')
  }
  return params.toString()
}

async function load({ withFacets = false } = {}) {
  const current = ++requestId
  loading.value = true
  error.value = ''
  try {
    const [facetData, data] = await Promise.all([
      withFacets ? api(`/lab-reports/facets?${queryString('facets')}`) : Promise.resolve(null),
      api(`/lab-reports?${queryString('list')}`),
    ])
    if (current !== requestId) return
    if (facetData) facets.value = facetData
    items.value = data.items
    total.value = data.total
    syncCalendar()
  } catch (problem) {
    if (current !== requestId) return
    if (problem.status === 401) emit('failed', problem)
    else error.value = problem.message
  } finally {
    if (current === requestId) loading.value = false
  }
}

function syncCalendar() {
  if (!items.value.length) return
  // 筛选后原来选中的日期可能已经没有报告，跟着结果走，避免日历停在空白的一天。
  if (!calendarReady.value || !byDay.value.get(selectedDay.value)) {
    selectedDay.value = items.value[0].report_date
  }
  calendarReady.value = true
  if (!manualMonth.value && !items.value.some(item => item.report_date.startsWith(calendarMonth.value))) {
    calendarMonth.value = items.value[0].report_date.slice(0, 7)
  }
}

const groups = computed(() => {
  const map = new Map()
  for (const item of items.value) {
    const key = item.report_date.slice(0, 7)
    if (!map.has(key)) map.set(key, [])
    map.get(key).push(item)
  }
  return [...map.entries()].map(([key, list]) => ({ key, title: monthTitle(key), items: list }))
})

const byDay = computed(() => {
  const map = new Map()
  for (const item of items.value) {
    if (!map.has(item.report_date)) map.set(item.report_date, [])
    map.get(item.report_date).push(item)
  }
  return map
})

const calendarDays = computed(() => monthDays(calendarMonth.value))
const dayReports = computed(() => byDay.value.get(selectedDay.value) || [])
const selectedDayTitle = computed(() => `${fullDate(selectedDay.value)} · ${weekdayLabel(selectedDay.value)}`)
const attentionTotal = computed(() => items.value.reduce((sum, item) => sum + item.attention_count, 0))
const hospitalTotal = computed(() => new Set(items.value.map(item => item.hospital).filter(Boolean)).size)

const itemFacets = computed(() => showAllItems.value ? facets.value.items : facets.value.items.slice(0, 8))
const hiddenCount = computed(() =>
  filters.value.hospitals.length + filters.value.doctors.length + filters.value.types.length
  + (filters.value.q.trim() ? 1 : 0))
const activeCount = computed(() =>
  filters.value.items.length + hiddenCount.value + (filters.value.range === 'all' ? 0 : 1))

function toggle(key, value) {
  const list = filters.value[key]
  const index = list.indexOf(value)
  if (index >= 0) list.splice(index, 1)
  else list.push(value)
  manualMonth.value = false
  load()
}

function selectRange(value) {
  filters.value.range = value
  manualMonth.value = false
  if (value !== 'custom') load({ withFacets: true })
}

function applyCustom() {
  if (!filters.value.from && !filters.value.to) {
    showTip('请选择起始或结束日期。', 'error')
    return
  }
  load({ withFacets: true })
}

function clearFilters() {
  filters.value = {
    range: 'all', from: '', to: '', items: [], hospitals: [], doctors: [], types: [], q: '',
  }
  manualMonth.value = false
  load({ withFacets: true })
}

function countOn(day) {
  return byDay.value.get(day)?.length || 0
}

function attentionOn(day) {
  return (byDay.value.get(day) || []).some(item => item.attention_count > 0)
}

function dayLabel(day) {
  const count = countOn(day)
  return count ? `${fullDate(day)}，${count} 份报告${attentionOn(day) ? '，有需关注项目' : ''}` : `${fullDate(day)}，没有报告`
}

function selectDay(day) {
  selectedDay.value = day
}

function shiftMonth(amount) {
  manualMonth.value = true
  calendarMonth.value = addMonths(calendarMonth.value, amount)
}

function imported() {
  view.value = 'list'
  calendarReady.value = false
  showTip('已保存这份检查报告。', 'success')
  load({ withFacets: true })
}

onMounted(() => load({ withFacets: true }))
</script>

<template>
  <div class="page-heading">
    <h1>{{ view === 'import' ? '导入检查单' : '检查报告' }}</h1>
    <div class="settings-controls">
      <button v-if="view === 'list'" class="button-primary" type="button" @click="view = 'import'">导入检查单</button>
      <button class="button-text" type="button" @click="view === 'import' ? view = 'list' : emit('close')">
        {{ view === 'import' ? '返回列表' : '返回' }}
      </button>
    </div>
  </div>

  <LabReportImport v-if="view === 'import'" :snapshot="snapshot" @saved="imported" @cancel="view = 'list'"
    @failed="problem => emit('failed', problem)" />

  <template v-else>
    <div class="lab-summary panel">
      <span><strong>{{ total }}</strong> 份报告</span>
      <span v-if="hospitalTotal">{{ hospitalTotal }} 家医院</span>
      <span v-if="items.length">最近 {{ items[0].report_date }}</span>
      <span v-if="attentionTotal" class="lab-state" data-flag="attention">
        <i aria-hidden="true"></i>{{ attentionTotal }} 项需关注
      </span>
    </div>

    <section class="lab-filters panel" aria-label="筛选报告">
      <div class="lab-filter-top">
        <div class="lab-ranges" role="group" aria-label="时间范围">
          <button v-for="preset in presets" :key="preset.value" class="button-text lab-chip" type="button"
            :aria-pressed="filters.range === preset.value" @click="selectRange(preset.value)">
            {{ preset.label }}
          </button>
        </div>
        <div class="settings-controls">
          <div class="lab-view-switch" role="group" aria-label="显示方式">
            <button class="button-text lab-chip" type="button" :aria-pressed="mode === 'timeline'" @click="mode = 'timeline'">时间线</button>
            <button class="button-text lab-chip" type="button" :aria-pressed="mode === 'calendar'" @click="mode = 'calendar'">日历</button>
          </div>
          <button class="button-secondary" type="button" :aria-expanded="showFilters"
            aria-controls="lab-more-filters" @click="showFilters = !showFilters">
            更多筛选<span v-if="hiddenCount"> · {{ hiddenCount }}</span>
          </button>
        </div>
      </div>

      <div v-if="filters.range === 'custom'" class="lab-custom-range">
        <label class="field"><span>起始日期</span><input v-model="filters.from" type="date"></label>
        <label class="field"><span>结束日期</span><input v-model="filters.to" type="date"></label>
        <button class="button-secondary" type="button" @click="applyCustom">应用</button>
      </div>

      <div v-if="facets.items.length" class="lab-facet">
        <span class="lab-facet-label">检查项目</span>
        <div class="lab-chips">
          <button v-for="facet in itemFacets" :key="facet.value" class="button-secondary lab-chip" type="button"
            :aria-pressed="filters.items.includes(facet.value)" @click="toggle('items', facet.value)">
            {{ facet.label }}<small>{{ facet.count }}</small>
          </button>
          <button v-if="facets.items.length > 8" class="button-text lab-chip" type="button"
            :aria-expanded="showAllItems" @click="showAllItems = !showAllItems">
            {{ showAllItems ? '收起' : `更多 ${facets.items.length - 8}` }}
          </button>
        </div>
      </div>

      <template v-if="showFilters">
        <div id="lab-more-filters" class="lab-more">
          <div v-if="facets.hospitals.length" class="lab-facet">
            <span class="lab-facet-label">医院</span>
            <div class="lab-chips">
              <button v-for="facet in facets.hospitals" :key="facet.value" class="button-secondary lab-chip" type="button"
                :aria-pressed="filters.hospitals.includes(facet.value)" @click="toggle('hospitals', facet.value)">
                {{ facet.label }}<small>{{ facet.count }}</small>
              </button>
            </div>
          </div>
          <div v-if="facets.doctors.length" class="lab-facet">
            <span class="lab-facet-label">医生</span>
            <div class="lab-chips">
              <button v-for="facet in facets.doctors" :key="facet.value" class="button-secondary lab-chip" type="button"
                :aria-pressed="filters.doctors.includes(facet.value)" @click="toggle('doctors', facet.value)">
                {{ facet.label }}<small>{{ facet.count }}</small>
              </button>
            </div>
          </div>
          <div v-if="facets.report_types.length > 1" class="lab-facet">
            <span class="lab-facet-label">报告类型</span>
            <div class="lab-chips">
              <button v-for="facet in facets.report_types" :key="facet.value" class="button-secondary lab-chip" type="button"
                :aria-pressed="filters.types.includes(facet.value)" @click="toggle('types', facet.value)">
                {{ facet.label }}<small>{{ facet.count }}</small>
              </button>
            </div>
          </div>
          <form class="lab-search" @submit.prevent="load({ withFacets: true })">
            <label class="field">
              <span>关键字</span>
              <input v-model="filters.q" type="search" placeholder="医院、医生、样本号、项目名" maxlength="60">
            </label>
            <button class="button-secondary" type="submit">搜索</button>
          </form>
        </div>
      </template>

      <div v-if="activeCount" class="lab-active">
        <span>已筛选 {{ activeCount }} 项</span>
        <button class="button-text" type="button" @click="clearFilters">清空筛选</button>
      </div>
    </section>

    <p v-if="error" class="lab-error" role="alert">{{ error }}
      <button class="button-text" type="button" @click="load({ withFacets: true })">重试</button>
    </p>
    <p v-else-if="loading && !items.length" class="lab-loading" role="status">正在读取报告…</p>

    <template v-else-if="!items.length">
      <section class="panel lab-empty">
        <h2>{{ total ? '没有符合筛选条件的报告' : '还没有检验报告' }}</h2>
        <p>{{ total ? '换个时间范围或去掉部分筛选试试。' : '把检查单照片和解析结果一起存进来，之后可以按项目、医院、医生查找。' }}</p>
        <button v-if="total" class="button-secondary" type="button" @click="clearFilters">清空筛选</button>
        <button v-else class="button-primary" type="button" @click="view = 'import'">导入第一份报告</button>
      </section>
    </template>

    <template v-else>
      <p v-if="total > items.length" class="lab-loading">共 {{ total }} 份，当前显示最近 {{ items.length }} 份。</p>

      <section v-if="mode === 'timeline'" class="lab-timeline" aria-label="报告时间线">
        <div v-for="group in groups" :key="group.key" class="lab-month">
          <h2 class="lab-month-title">{{ group.title }}<small>{{ group.items.length }} 份</small></h2>
          <ol class="lab-events">
            <li v-for="report in group.items" :key="report.id" class="lab-event">
              <div class="lab-event-date">
                <strong>{{ shortDate(report.report_date) }}</strong>
                <span>{{ weekdayLabel(report.report_date) }}</span>
                <span class="lab-event-ga">{{ gestationLabel(report.ga_days) }}</span>
              </div>
              <div class="lab-rail" aria-hidden="true"><i></i></div>
              <LabReportCard :report="report" @changed="load()" @failed="problem => emit('failed', problem)" />
            </li>
          </ol>
        </div>
      </section>

      <section v-else class="lab-calendar" aria-label="报告日历">
        <div class="panel lab-calendar-month">
          <div class="section-heading">
            <button class="button-secondary" type="button" aria-label="上个月" @click="shiftMonth(-1)">‹</button>
            <h2 aria-live="polite">{{ monthTitle(calendarMonth) }}</h2>
            <button class="button-secondary" type="button" aria-label="下个月" @click="shiftMonth(1)">›</button>
          </div>
          <div class="calendar-grid calendar-week" aria-hidden="true">
            <span v-for="day in week" :key="day">{{ day }}</span>
          </div>
          <div class="calendar-grid" role="group" aria-label="选择日期">
            <template v-for="(day, index) in calendarDays" :key="day || index">
              <span v-if="!day" aria-hidden="true"></span>
              <button v-else class="calendar-date" type="button" :aria-pressed="day === selectedDay"
                :aria-label="dayLabel(day)" :aria-current="day === snapshot.today ? 'date' : undefined" @click="selectDay(day)">
                <span>{{ Number(day.slice(-2)) }}</span>
                <span class="calendar-markers" aria-hidden="true">
                  <i v-for="number in Math.min(countOn(day), 3)" :key="number" class="calendar-mark" data-kind="lab"
                    :data-flag="attentionOn(day) ? 'attention' : 'normal'"></i>
                </span>
              </button>
            </template>
          </div>
        </div>
        <div class="panel lab-day">
          <h2>{{ selectedDayTitle }}</h2>
          <p v-if="!dayReports.length" class="settings-help">当天没有报告。</p>
          <div v-else class="lab-day-list">
            <LabReportCard v-for="report in dayReports" :key="report.id" :report="report"
              @changed="load()" @failed="problem => emit('failed', problem)" />
          </div>
        </div>
      </section>
    </template>
  </template>
</template>
