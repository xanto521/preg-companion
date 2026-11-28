<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../api/recorder'
import { showTip } from '../tips'
import ConfirmTip from './ConfirmTip.vue'
import {
  historyDelta, reportPayload, resultValue, shortDate, sparkline, timestampLabel, trimNumber,
} from './lab'

const props = defineProps({
  report: { type: Object, required: true },
})
const emit = defineEmits(['changed', 'failed'])

const expanded = ref(false)
const detail = ref(null)
const loading = ref(false)
const error = ref('')
const editing = ref(false)
const form = ref(null)
const saving = ref(false)
const deleting = ref(false)
const uploading = ref(false)
const photoInput = ref(null)

const metaLine = computed(() => {
  const parts = [props.report.doctor, props.report.department]
  if (props.report.sample_id) parts.push(`样本号 ${props.report.sample_id}`)
  return parts.filter(Boolean).join(' · ') || '门诊检验'
})

const trends = computed(() => {
  const map = {}
  for (const result of detail.value?.results || []) {
    const line = sparkline(result.history)
    if (!line) continue
    map[result.item_code] = { line, delta: historyDelta(result.history) }
  }
  return map
})

function deltaText(trend) {
  if (!trend?.delta) return ''
  const { diff, ratio, days, previous, last } = trend.delta
  const percent = ratio == null ? '' : ` · ${diff >= 0 ? '+' : ''}${(ratio * 100).toFixed(0)}%`
  return `${shortDate(previous.day)} ${trimNumber(previous.value)} → ${shortDate(last.day)} ${trimNumber(last.value)}（${days} 天${percent}）`
}

async function toggle() {
  expanded.value = !expanded.value
  if (expanded.value && !detail.value) await loadDetail()
}

async function loadDetail() {
  loading.value = true
  error.value = ''
  try {
    detail.value = await api(`/lab-reports/${props.report.id}`)
  } catch (problem) {
    if (problem.status === 401) emit('failed', problem)
    else error.value = problem.message
  } finally {
    loading.value = false
  }
}

function startEdit() {
  if (!detail.value) return
  editing.value = true
  form.value = {
    report_date: detail.value.report_date,
    hospital: detail.value.hospital || '',
    hospital_second: detail.value.hospital_second || '',
    doctor: detail.value.doctor || '',
    department: detail.value.department || '',
    summary: detail.value.summary || '',
    viewer_visible: detail.value.viewer_visible,
    viewer_note: detail.value.viewer_note || '',
    results: detail.value.results.map(result => ({
      ...result,
      input: result.value_num != null ? String(result.value_num) : result.value_text || '',
    })),
  }
}

function parseInput(text) {
  const value = (text ?? '').trim()
  if (!value) return { value_num: null, value_text: null }
  if (/^-?\d+(\.\d+)?$/.test(value)) return { value_num: Number(value), value_text: null }
  return { value_num: null, value_text: value }
}

function nullable(text) {
  const value = (text ?? '').trim()
  return value || null
}

async function save() {
  saving.value = true
  try {
    const payload = reportPayload(detail.value)
    payload.report_date = form.value.report_date
    payload.hospital = nullable(form.value.hospital)
    payload.hospital_second = nullable(form.value.hospital_second)
    payload.doctor = nullable(form.value.doctor)
    payload.department = nullable(form.value.department)
    payload.summary = nullable(form.value.summary)
    payload.viewer_visible = form.value.viewer_visible
    payload.viewer_note = nullable(form.value.viewer_note)
    payload.results = form.value.results.map(item => ({
      name: item.name,
      short_name: item.short_name,
      unit: item.unit,
      ranges: item.ranges,
      ...parseInput(item.input),
    }))
    payload.version = detail.value.version
    detail.value = await api(`/lab-reports/${detail.value.id}`, { method: 'PUT', data: payload })
    editing.value = false
    showTip('已保存这份报告。', 'success')
    emit('changed')
  } catch (problem) {
    if (problem.status === 401) emit('failed', problem)
    else if (problem.status === 409) {
      editing.value = false
      await loadDetail()
      showTip(problem.message, 'error')
    } else showTip(problem.message, 'error')
  } finally {
    saving.value = false
  }
}

async function remove() {
  saving.value = true
  try {
    await api(`/lab-reports/${detail.value.id}?version=${detail.value.version}`, { method: 'DELETE' })
    showTip('已删除这份报告。', 'success')
    emit('changed')
  } catch (problem) {
    deleting.value = false
    if (problem.status === 401) emit('failed', problem)
    else showTip(problem.message, 'error')
  } finally {
    saving.value = false
  }
}

async function uploadPhoto(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 20 * 1024 * 1024) {
    showTip('每个附件最多 20 MB。', 'error')
    return
  }
  uploading.value = true
  try {
    const data = new FormData()
    data.append('kind', 'report')
    data.append('file', file)
    await api(`/lab-reports/${props.report.id}/attachments`, { method: 'POST', data })
    await loadDetail()
    showTip('照片已保存。', 'success')
    emit('changed')
  } catch (problem) {
    if (problem.status === 401) emit('failed', problem)
    else showTip(problem.message, 'error')
  } finally {
    uploading.value = false
  }
}

watch(() => props.report.version, async () => {
  if (expanded.value) await loadDetail()
})
</script>

<template>
  <article class="lab-card panel" :data-open="expanded">
    <button class="lab-card-toggle" type="button" :aria-expanded="expanded" @click="toggle">
      <span class="lab-card-top">
        <span class="lab-type">{{ report.report_type || '检验报告' }}</span>
        <span v-if="report.attention_count" class="lab-state" data-flag="attention">
          <i aria-hidden="true"></i>需关注 {{ report.attention_count }} 项
        </span>
        <span v-else class="lab-state" data-flag="normal"><i aria-hidden="true"></i>在参考范围内</span>
        <span v-if="report.image_id" class="lab-photo-mark">有原图</span>
      </span>
      <span class="lab-card-title">
        {{ report.hospital || '未填写医院' }}
        <small v-if="report.hospital_second && report.hospital_second !== report.hospital">{{ report.hospital_second }}</small>
      </span>
      <span class="lab-card-meta">{{ metaLine }}</span>
      <span class="lab-values-inline">
        <span v-for="result in report.results_preview" :key="result.item_code + result.name" class="lab-value">
          <small>{{ result.item_name }}</small>
          <strong>{{ resultValue(result) }}</strong>
          <small v-if="result.unit">{{ result.unit }}</small>
          <em v-if="result.flag === 'high' || result.flag === 'low'" class="lab-flag" :data-flag="result.flag">
            {{ result.flag_label }}
          </em>
        </span>
        <span v-if="report.result_count > report.results_preview.length" class="lab-value-more">
          +{{ report.result_count - report.results_preview.length }} 项
        </span>
      </span>
      <span class="lab-card-foot">
        {{ expanded ? '收起' : '查看结果' }}<i class="lab-chevron" aria-hidden="true"></i>
      </span>
    </button>

    <div v-if="expanded" class="lab-detail">
      <p v-if="loading" role="status">正在读取报告…</p>
      <template v-else-if="error">
        <p class="settings-help">{{ error }}</p>
        <button class="button-secondary" type="button" @click="loadDetail">重试</button>
      </template>
      <template v-else-if="detail">
        <div v-if="editing" class="lab-edit">
          <form class="fields" @submit.prevent="save">
            <div class="field-row">
              <label class="field"><span>报告日期</span><input v-model="form.report_date" type="date" required></label>
              <label class="field"><span>医院</span><input v-model="form.hospital" maxlength="150"></label>
            </div>
            <div class="field-row">
              <label class="field"><span>报告单位</span><input v-model="form.hospital_second" maxlength="150"></label>
              <label class="field"><span>医生</span><input v-model="form.doctor" maxlength="100"></label>
            </div>
            <div class="field-row">
              <label class="field"><span>科室</span><input v-model="form.department" maxlength="100"></label>
              <label class="field"><span>小结</span><input v-model="form.summary" maxlength="4000"></label>
            </div>
            <fieldset class="lab-edit-results">
              <legend>检验结果</legend>
              <label v-for="item in form.results" :key="item.name" class="lab-edit-result">
                <span>{{ item.name }}</span>
                <span class="unit-input">
                  <input v-model="item.input" inputmode="decimal" :aria-label="`${item.name} 结果`">
                  <span>{{ item.unit }}</span>
                </span>
              </label>
            </fieldset>
            <label class="check-field"><input v-model="form.viewer_visible" type="checkbox">允许家人看到这次检查</label>
            <label class="field">
              <span>写给家人的说明 <small>只共享这段文字，不共享数值</small></span>
              <textarea v-model="form.viewer_note" rows="2" maxlength="2000"></textarea>
            </label>
            <p class="lab-edit-note">改动只影响这份报告；孕周与参考范围会按报告日期重新计算。</p>
            <div class="lab-edit-actions">
              <button class="button-primary" type="submit" :disabled="saving">{{ saving ? '正在保存…' : '保存修改' }}</button>
              <button class="button-text" type="button" :disabled="saving" @click="editing = false">取消</button>
            </div>
          </form>
        </div>

        <template v-else>
          <figure v-if="detail.image_id" class="lab-photo">
            <a :href="`/api/lab-reports/${detail.id}/attachments/${detail.image_id}?inline=1`" target="_blank" rel="noopener">
              <img :src="`/api/lab-reports/${detail.id}/attachments/${detail.image_id}`"
                :alt="`${detail.hospital || ''} ${detail.report_date} 检查单原图`" loading="lazy">
            </a>
            <figcaption>检查单原图 · 点击查看大图</figcaption>
          </figure>

          <ul class="lab-results">
            <li v-for="result in detail.results" :key="result.item_code + result.name" class="lab-result">
              <div class="lab-result-head">
                <span class="lab-result-name">
                  {{ result.name }}
                  <small v-if="result.short_name">{{ result.short_name }}</small>
                </span>
                <span class="lab-state" :data-flag="result.flag"><i aria-hidden="true"></i>{{ result.flag_label }}</span>
              </div>
              <p class="lab-result-value">
                <strong>{{ resultValue(result) }}</strong><small>{{ result.unit }}</small>
              </p>
              <p class="lab-result-ref">
                参考 {{ result.reference }}
                <span v-if="result.reference_label">{{ result.reference_label }}</span>
              </p>
              <details v-if="result.ranges.length > 1" class="lab-range-details">
                <summary>全部参考范围</summary>
                <ul>
                  <li v-for="(range, index) in result.ranges" :key="index" :data-matched="index === result.matched_index">
                    {{ range.label }}：{{ range.text }}
                  </li>
                </ul>
              </details>
              <div v-if="trends[result.item_code]" class="lab-history">
                <div class="lab-history-head">
                  <span>历次{{ result.item_name }}</span>
                  <small>{{ deltaText(trends[result.item_code]) }}</small>
                </div>
                <svg class="lab-spark" viewBox="0 0 260 48" role="img" :aria-label="`${result.item_name} 历次数值趋势`">
                  <polyline :points="trends[result.item_code].line.polyline" fill="none"
                    stroke="var(--color-chart-1)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
                  <circle :cx="trends[result.item_code].line.last.x" :cy="trends[result.item_code].line.last.y"
                    r="3" fill="var(--color-chart-1)" />
                </svg>
              </div>
            </li>
          </ul>

          <dl class="lab-meta">
            <div><dt>采样时间</dt><dd>{{ timestampLabel(detail.sampling_at) || '—' }}</dd></div>
            <div><dt>报告时间</dt><dd>{{ timestampLabel(detail.reported_at) || '—' }}</dd></div>
            <div><dt>送检医生</dt><dd>{{ detail.doctor || '—' }}</dd></div>
            <div><dt>科室</dt><dd>{{ detail.department || '—' }}</dd></div>
            <div><dt>检验 / 审核</dt><dd>{{ [detail.tester, detail.reviewer].filter(Boolean).join(' / ') || '—' }}</dd></div>
            <div><dt>样本</dt><dd>{{ [detail.sample_type, detail.sample_id ? `样本号 ${detail.sample_id}` : ''].filter(Boolean).join(' · ') || '—' }}</dd></div>
            <div v-if="detail.medical_record_no"><dt>病历号</dt><dd>{{ detail.medical_record_no }}</dd></div>
            <div v-if="detail.diagnosis"><dt>诊断</dt><dd>{{ detail.diagnosis }}</dd></div>
            <div v-if="detail.hospital_second && detail.hospital_second !== detail.hospital">
              <dt>报告单位</dt><dd>{{ detail.hospital_second }}</dd>
            </div>
            <div v-if="detail.summary"><dt>小结</dt><dd>{{ detail.summary }}</dd></div>
          </dl>

          <p class="lab-disclaimer">参考范围按报告原文与孕周匹配，只作记录，不代替医生判断。</p>

          <div class="lab-actions">
            <button class="button-secondary" type="button" :disabled="saving" @click="startEdit">编辑</button>
            <label class="button-text lab-upload">
              {{ uploading ? '正在上传…' : detail.image_id ? '更换照片' : '补传照片' }}
              <input ref="photoInput" type="file" accept="image/jpeg,image/png,image/webp" :disabled="uploading" @change="uploadPhoto">
            </label>
            <button class="button-text lab-danger" type="button" :disabled="saving" @click="deleting = true">删除</button>
          </div>
        </template>
      </template>
    </div>

    <ConfirmTip v-if="deleting" message="删除这份检验报告和它的照片？" action="确认删除"
      :busy="saving" @cancel="deleting = false" @confirm="remove" />
  </article>
</template>
