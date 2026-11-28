export const flagLabels = { normal: '正常', high: '偏高', low: '偏低', unknown: '未判定' }

const weekdays = ['日', '一', '二', '三', '四', '五', '六']

export function trimNumber(value) {
  const number = Number(value)
  if (value == null || value === '' || !Number.isFinite(number)) return '—'
  if (Number.isInteger(number)) return String(number)
  return String(Math.round(number * 100) / 100)
}

export function resultValue(result) {
  if (result.value_text) return result.value_text
  if (result.value_num != null) return trimNumber(result.value_num)
  return '—'
}

/** 数值、比较符（<0.80）和纯文字结果都转成提交给接口的字段。 */
export function parseResultInput(text) {
  const value = (text ?? '').trim()
  if (!value) return { value_num: null, value_text: null }
  const comparator = value.match(/^([<>≤≥])\s*(-?\d+(?:\.\d+)?)$/)
  if (comparator) return { value_num: Number(comparator[2]), value_text: value }
  if (/^-?\d+(\.\d+)?$/.test(value)) return { value_num: Number(value), value_text: null }
  return { value_num: null, value_text: value }
}

export function shortDate(day) {
  return `${Number(day.slice(5, 7))}/${Number(day.slice(8, 10))}`
}

export function weekdayLabel(day) {
  return '周' + weekdays[new Date(day + 'T00:00:00Z').getUTCDay()]
}

export function fullDate(day) {
  const [year, month, date] = day.split('-')
  return `${year} 年 ${Number(month)} 月 ${Number(date)} 日`
}

export function monthTitle(key) {
  const [year, month] = key.split('-')
  return `${year} 年 ${Number(month)} 月`
}

export function addMonths(key, amount) {
  const date = new Date(key + '-01T00:00:00Z')
  date.setUTCMonth(date.getUTCMonth() + amount)
  return date.toISOString().slice(0, 7)
}

export function monthDays(key) {
  const first = new Date(key + '-01T00:00:00Z')
  const offset = (first.getUTCDay() + 6) % 7
  const days = Array.from({ length: offset }, () => null)
  const end = new Date(first)
  end.setUTCMonth(end.getUTCMonth() + 1, 0)
  for (let index = 1; index <= end.getUTCDate(); index++) {
    days.push(`${key}-${String(index).padStart(2, '0')}`)
  }
  return days
}

export function daysAgo(day, amount) {
  const date = new Date(day + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() - amount)
  return date.toISOString().slice(0, 10)
}

/** 预览时用户改了数值，本地按同一条参考范围重算状态，避免预览与保存后不一致。 */
export function evaluateLocally(value, range) {
  const number = Number(value)
  if (value === '' || value == null || !Number.isFinite(number) || !range) return 'unknown'
  if (range.low != null && number < range.low) return 'low'
  if (range.high != null && number > range.high) return 'high'
  return 'normal'
}

export function historyNumeric(history) {
  return (history || []).filter(point => point.value != null)
}

export function historyDelta(history) {
  const points = historyNumeric(history)
  if (points.length < 2) return null
  const last = points[points.length - 1]
  const previous = points[points.length - 2]
  const diff = last.value - previous.value
  return {
    last,
    previous,
    diff,
    ratio: previous.value ? diff / previous.value : null,
    days: Math.round((Date.parse(last.day) - Date.parse(previous.day)) / 86400000),
  }
}

export function sparkline(history, width = 260, height = 48) {
  const points = historyNumeric(history)
  if (points.length < 2) return null
  const values = points.map(point => point.value)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || Math.abs(max) || 1
  const step = (width - 12) / (points.length - 1)
  const coords = points.map((point, index) => {
    const x = 6 + index * step
    const y = height - 6 - ((point.value - min) / span) * (height - 12)
    return { x, y, point }
  })
  return {
    polyline: coords.map(item => `${item.x.toFixed(1)},${item.y.toFixed(1)}`).join(' '),
    last: coords[coords.length - 1],
    min,
    max,
  }
}

/** 把详情对象收敛成 PUT/POST 需要的字段，避免把 id、flag 等计算字段发回服务端。 */
export function reportPayload(detail) {
  return {
    report_date: detail.report_date,
    kind: detail.kind || 'lab',
    exam_item: detail.exam_item,
    instrument: detail.instrument,
    body: detail.body || [],
    impressions: detail.impressions || [],
    report_type: detail.report_type,
    hospital: detail.hospital,
    hospital_second: detail.hospital_second,
    department: detail.department,
    doctor: detail.doctor,
    patient_name: detail.patient_name,
    patient_type: detail.patient_type,
    medical_record_no: detail.medical_record_no,
    diagnosis: detail.diagnosis,
    sample_id: detail.sample_id,
    sample_type: detail.sample_type,
    sampling_at: detail.sampling_at,
    received_at: detail.received_at,
    reported_at: detail.reported_at,
    tester: detail.tester,
    reviewer: detail.reviewer,
    summary: detail.summary,
    viewer_visible: detail.viewer_visible,
    viewer_note: detail.viewer_note,
    results: detail.results.map(result => ({
      name: result.name,
      short_name: result.short_name,
      value_num: result.value_num,
      value_text: result.value_text,
      unit: result.unit,
      ranges: result.ranges.map(range => ({
        label: range.label,
        group: range.group,
        text: range.text,
        low: range.low,
        high: range.high,
        ga_from: range.ga_from,
        ga_to: range.ga_to,
      })),
    })),
  }
}

export function displayTime(value) {
  if (!value) return ''
  return value.slice(11, 16)
}

export function timestampLabel(value) {
  if (!value) return ''
  return `${value.slice(0, 10).replaceAll('-', '/')} ${value.slice(11, 16)}`
}
