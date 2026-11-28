<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { useDropZone, useEventListener, useFileDialog } from '@vueuse/core'
import { api } from '../api/recorder'
import { showTip } from '../tips'
import { evaluateLocally, flagLabels, parseResultInput } from './lab'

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
const zone = ref(null)
const MAX_PHOTO_BYTES = 20 * 1024 * 1024

const ready = computed(() => {
  if (!draft.value) return false
  if (draft.value.kind === 'ultrasound') return Boolean(draft.value.body.length || draft.value.impressions.length)
  return Boolean(draft.value.results.length)
})
const showAllResults = ref(false)
const previewResults = computed(() => {
  if (!draft.value) return []
  return showAllResults.value ? draft.value.results : draft.value.results.slice(0, 6)
})
const flaggedCount = computed(() => {
  if (!draft.value) return 0
  return draft.value.results.filter(result => ['high', 'low'].includes(flagOf(result))).length
})

const { open: openPhotoPicker, onChange: onPhotoPicked } = useFileDialog({
  accept: 'image/jpeg,image/png,image/webp',
  multiple: false,
  reset: true,
})
onPhotoPicked(files => {
  if (files?.length) acceptPhoto(files[0])
})

const { isOverDropZone } = useDropZone(zone, {
  multiple: false,
  onDrop: files => {
    if (files?.length) acceptPhoto(files[0])
  },
})

// 拖到区域外时不要让浏览器直接打开文件，否则会离开当前页面。
useEventListener(window, 'dragover', event => {
  if (event.dataTransfer?.types.includes('Files')) event.preventDefault()
})
useEventListener(window, 'drop', event => {
  if (event.dataTransfer?.types.includes('Files')) event.preventDefault()
})

useEventListener(window, 'paste', event => {
  const items = event.clipboardData?.items
  const item = items && [...items].find(entry => entry.kind === 'file' && entry.type.startsWith('image/'))
  const file = item?.getAsFile()
  if (!file) return
  event.preventDefault()
  if (acceptPhoto(file)) showTip('已粘贴检查单照片。')
})

function nullable(text) {
  const value = (text ?? '').trim()
  return value || null
}

function flagOf(result) {
  return evaluateLocally(parseResultInput(result.input).value_num, result.ranges[result.matched_index] || null)
}

function pastedFile(file) {
  if (file.name && !/^image\.(png|jpe?g|webp)$/i.test(file.name)) return file
  const extension = file.type === 'image/png' ? 'png' : file.type === 'image/webp' ? 'webp' : 'jpg'
  return new File([file], `粘贴的检查单.${extension}`, { type: file.type })
}

function acceptPhoto(input) {
  const file = pastedFile(input)
  if (!file.type.startsWith('image/')) {
    showTip('请选择 JPG、PNG 或 WebP 图片。', 'error')
    return false
  }
  if (file.size > MAX_PHOTO_BYTES) {
    showTip('每张照片最多 20 MB。', 'error')
    return false
  }
  clearImage()
  photo.value = file
  previewUrl.value = URL.createObjectURL(file)
  return true
}

function sizeLabel(bytes) {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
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
      summary: data.summary || '',
      kind: data.kind || 'lab',
      exam_item: data.exam_item || '',
      instrument: data.instrument || '',
      body: data.body || [],
      impressions: data.impressions || [],
      results: data.results.map(result => ({
        ...result,
        input: result.value_text || (result.value_num != null ? String(result.value_num) : ''),
      })),
    }
    viewerVisible.value = true
    showAllResults.value = false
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
      kind: draft.value.kind,
      report_type: nullable(draft.value.report_type),
      exam_item: nullable(draft.value.exam_item),
      instrument: nullable(draft.value.instrument),
      body: draft.value.body,
      impressions: draft.value.impressions,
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
      summary: nullable(draft.value.summary),
      results: draft.value.results.map(result => ({
        name: result.name,
        short_name: result.short_name,
        unit: nullable(result.unit),
        ranges: result.ranges,
        ...parseResultInput(result.input),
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
      <button ref="zone" class="lab-dropzone" type="button" :data-active="isOverDropZone"
        :data-filled="Boolean(previewUrl)" aria-label="选择检查单照片，支持拖入或粘贴"
        @click="openPhotoPicker()">
        <template v-if="previewUrl">
          <img :src="previewUrl" :alt="photo?.name || '待上传的检查单照片'">
          <span class="lab-dropzone-hint">
            {{ isOverDropZone ? '松手即可替换这张照片' : '点击更换，也可以拖入或粘贴新照片' }}
          </span>
        </template>
        <template v-else>
          <span class="lab-dropzone-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor"
              stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="4" width="18" height="16" rx="3"></rect>
              <circle cx="8.5" cy="9.5" r="1.5"></circle>
              <path d="M21 15.5 16.5 11 9.5 18.5"></path>
            </svg>
          </span>
          <strong>{{ isOverDropZone ? '松手即可添加这张照片' : '拖入检查单照片，或点击选择' }}</strong>
          <small>也可以直接粘贴（⌘V / Ctrl+V）；支持 JPG、PNG、WebP，单张 20 MB 以内</small>
        </template>
      </button>
      <div v-if="photo" class="lab-photo-meta">
        <small>{{ photo.name }} · {{ sizeLabel(photo.size) }}</small>
        <button class="button-text" type="button" @click="clearImage">移除照片</button>
      </div>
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
      <p class="settings-help">
        <template v-if="draft.kind === 'ultrasound'">
          共 {{ draft.body.length }} 段描述{{ draft.impressions.length ? `、${draft.impressions.length} 条提示` : '' }}
        </template>
        <template v-else>
          共 {{ draft.results.length }} 项{{ flaggedCount ? `，其中 ${flaggedCount} 项超出参考范围` : '，全部在参考范围内' }}
        </template>
      </p>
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
        <label class="field">
          <span>{{ draft.kind === 'ultrasound' ? '检查号' : '样本号' }}</span>
          <input v-model="draft.sample_id" maxlength="60">
        </label>
      </div>
      <label v-if="draft.kind === 'ultrasound'" class="field">
        <span>检查项目</span>
        <input v-model="draft.exam_item" maxlength="120" placeholder="如：经阴道子宫附件">
      </label>

      <template v-if="draft.kind === 'ultrasound'">
        <div v-if="draft.body.length" class="lab-sections">
          <div v-for="section in draft.body" :key="section.label" class="lab-section">
            <h3>{{ section.label }}</h3>
            <p>{{ section.text }}</p>
          </div>
        </div>
        <div v-if="draft.impressions.length" class="lab-impressions">
          <h3>超声提示</h3>
          <ul>
            <li v-for="item in draft.impressions" :key="item">{{ item }}</li>
          </ul>
        </div>
      </template>

      <div v-if="draft.kind !== 'ultrasound' && draft.results.length" class="lab-preview-results">
        <div v-for="(result, index) in previewResults" :key="index" class="lab-preview-result">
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

      <button v-if="draft.kind !== 'ultrasound' && draft.results.length > 6" class="button-text lab-preview-toggle" type="button"
        :aria-expanded="showAllResults" @click="showAllResults = !showAllResults">
        {{ showAllResults ? '收起结果' : `展开全部 ${draft.results.length} 项` }}
      </button>
      <p v-if="draft.summary" class="lab-report-remark">报告备注：{{ draft.summary }}</p>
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
