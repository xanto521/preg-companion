<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { api } from '../api/recorder'
import { showTip } from '../tips'
import { evaluateLocally, flagLabels } from './lab'

const props = defineProps({ snapshot: { type: Object, required: true } })
const emit = defineEmits(['saved', 'cancel', 'failed'])

const jsonText = ref('')
const photo = ref(null)
const previewUrl = ref('')
const rawPayload = ref(null)
const draft = ref(null)
const parsing = ref(false)
const saving = ref(false)
const error = ref('')
const viewerVisible = ref(true)

const ready = computed(() => Boolean(draft.value && draft.value.results.length))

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

function flagOf(result) {
  return evaluateLocally(parseInput(result.input).value_num, result.ranges[result.matched_index] || null)
}

function chooseImage(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 20 * 1024 * 1024) {
    showTip('每个附件最多 20 MB。', 'error')
    return
  }
  clearImage()
  photo.value = file
  previewUrl.value = URL.createObjectURL(file)
}

function clearImage() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  photo.value = null
}

async function readJsonFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 512 * 1024) {
    showTip('JSON 文件不能超过 512 KB。', 'error')
    return
  }
  jsonText.value = await file.text()
  await parse()
}

async function parse() {
  parsing.value = true
  error.value = ''
  try {
    const data = await api('/lab-reports/preview', {
      method: 'POST',
      data: { payload: jsonText.value },
    })
    rawPayload.value = safeParse(jsonText.value)
    draft.value = {
      ...data,
      report_date: data.report_date || props.snapshot.today,
      hospital: data.hospital || '',
      hospital_second: data.hospital_second || '',
      doctor: data.doctor || '',
      department: data.department || '',
      sample_id: data.sample_id || '',
      results: data.results.map(result => ({
        ...result,
        input: result.value_num != null ? String(result.value_num) : result.value_text || '',
      })),
    }
    viewerVisible.value = true
  } catch (problem) {
    if (problem.status === 401) emit('failed', problem)
    else error.value = problem.message
  } finally {
    parsing.value = false
  }
}

function safeParse(text) {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

async function save() {
  if (!draft.value.report_date) {
    showTip('请填写报告日期。', 'error')
    return
  }
  saving.value = true
  try {
    const payload = {
      report_date: draft.value.report_date,
      report_type: nullable(draft.value.report_type),
      hospital: nullable(draft.value.hospital),
      hospital_second: nullable(draft.value.hospital_second),
      department: nullable(draft.value.department),
      doctor: nullable(draft.value.doctor),
      patient_name: nullable(draft.value.patient_name),
      patient_type: nullable(draft.value.patient_type),
      medical_record_no: nullable(draft.value.medical_record_no),
      diagnosis: nullable(draft.value.diagnosis),
      sample_id: nullable(draft.value.sample_id),
      sample_type: nullable(draft.value.sample_type),
      sampling_at: draft.value.sampling_at,
      received_at: draft.value.received_at,
      reported_at: draft.value.reported_at,
      tester: nullable(draft.value.tester),
      reviewer: nullable(draft.value.reviewer),
      summary: null,
      viewer_visible: viewerVisible.value,
      viewer_note: null,
      raw: rawPayload.value,
      results: draft.value.results.map(result => ({
        name: result.name,
        short_name: result.short_name,
        unit: nullable(result.unit),
        ranges: result.ranges,
        ...parseInput(result.input),
      })),
    }
    const report = await api('/lab-reports', { method: 'POST', data: payload })
    if (photo.value) {
      const data = new FormData()
      data.append('kind', 'report')
      data.append('file', photo.value)
      try {
        await api(`/lab-reports/${report.id}/attachments`, { method: 'POST', data })
      } catch (problem) {
        if (problem.status === 401) throw problem
        showTip(`报告已保存，照片未上传。${problem.message}`, 'error')
        emit('saved')
        return
      }
    }
    emit('saved')
  } catch (problem) {
    if (problem.status === 401) emit('failed', problem)
    else showTip(problem.message, 'error')
  } finally {
    saving.value = false
  }
}

onBeforeUnmount(clearImage)
</script>

<template>
  <div class="lab-import">
    <section class="panel fields">
      <h2>1. 检查单照片</h2>
      <p class="settings-help">照片和结果一起存档，只有记录者能看到原图。</p>
      <div class="settings-controls">
        <label class="button-secondary lab-file-button">
          {{ photo ? '更换照片' : '选择照片' }}
          <input type="file" accept="image/jpeg,image/png,image/webp" @change="chooseImage">
        </label>
        <button v-if="photo" class="button-text" type="button" @click="clearImage">移除</button>
        <small v-if="photo">{{ photo.name }}</small>
      </div>
      <figure v-if="previewUrl" class="lab-upload-preview">
        <img :src="previewUrl" alt="待上传的检查单照片">
      </figure>
    </section>

    <section class="panel fields">
      <h2>2. 解析结果 JSON</h2>
      <p class="settings-help">粘贴检查单解析工具输出的 JSON，或从 .json 文件读取。</p>
      <textarea v-model="jsonText" class="lab-json" rows="8" spellcheck="false"
        placeholder='{"report": { … }, "patient": { … }, "testResults": [ … ]}'
        aria-label="检查单解析结果 JSON"></textarea>
      <div class="settings-controls">
        <button class="button-secondary" type="button" :disabled="parsing || !jsonText.trim()" @click="parse">
          {{ parsing ? '正在解析…' : '解析预览' }}
        </button>
        <label class="button-text lab-file-button">
          从文件读取
          <input type="file" accept=".json,application/json" @change="readJsonFile">
        </label>
      </div>
      <p v-if="error" class="lab-error" role="alert">{{ error }}</p>
    </section>

    <section v-if="draft" class="panel fields">
      <div class="section-heading">
        <h2>3. 核对后保存</h2>
        <span class="lab-state" :data-flag="draft.warnings.length ? 'attention' : 'normal'">
          <i aria-hidden="true"></i>{{ draft.warnings.length ? '请核对' : '已识别' }}
        </span>
      </div>
      <div class="field-row">
        <label class="field"><span>报告日期</span><input v-model="draft.report_date" type="date" required></label>
        <label class="field"><span>医院</span><input v-model="draft.hospital" maxlength="150"></label>
      </div>
      <div class="field-row">
        <label class="field"><span>报告单位</span><input v-model="draft.hospital_second" maxlength="150"></label>
        <label class="field"><span>医生</span><input v-model="draft.doctor" maxlength="100"></label>
      </div>
      <div class="field-row">
        <label class="field"><span>科室</span><input v-model="draft.department" maxlength="100"></label>
        <label class="field"><span>样本号</span><input v-model="draft.sample_id" maxlength="60"></label>
      </div>

      <div v-if="draft.results.length" class="lab-preview-results">
        <div v-for="(result, index) in draft.results" :key="index" class="lab-preview-result">
          <div class="lab-result-head">
            <span class="lab-result-name">
              {{ result.item_name }}
              <small>{{ result.name }}</small>
            </span>
            <span class="lab-state" :data-flag="flagOf(result)"><i aria-hidden="true"></i>{{ flagLabels[flagOf(result)] }}</span>
          </div>
          <label class="unit-input">
            <span class="visually-hidden">{{ result.item_name }} 结果</span>
            <input v-model="result.input" inputmode="decimal">
            <span>{{ result.unit }}</span>
          </label>
          <p class="lab-result-ref">
            参考 {{ result.reference }}
            <span v-if="result.reference_label">{{ result.reference_label }}</span>
          </p>
        </div>
      </div>

      <p v-for="warning in draft.warnings" :key="warning" class="lab-warning">{{ warning }}</p>
      <label class="check-field"><input v-model="viewerVisible" type="checkbox">允许家人看到这次检查</label>
      <p class="lab-edit-note">家人只会看到检查日期和之后补充的说明，看不到具体数值。</p>
    </section>

    <div v-if="ready" class="editor-actions">
      <button class="button-primary" type="button" :disabled="saving" @click="save">
        {{ saving ? '正在保存…' : '保存检查报告' }}
      </button>
      <button class="button-text" type="button" :disabled="saving" @click="emit('cancel')">取消</button>
    </div>
  </div>
</template>
