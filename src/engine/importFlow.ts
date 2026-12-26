// Browser-native report import: validate, parse in the page, then persist in IndexedDB.
import type { RunPayload } from '../lib'
import { buildRunFromFile, SUPPORTED_EXTENSIONS } from './mt5'
import { saveUploadedRun } from './uploadStore'

export const MAX_REPORT_BYTES = 100 * 1024 * 1024

function extensionOf(name: string): string {
  const lower = String(name).toLowerCase()
  const dot = lower.lastIndexOf('.')
  return dot >= 0 ? lower.slice(dot) : ''
}

export function validateReportFile(file: Pick<File, 'name' | 'size'>): void {
  const ext = extensionOf(file.name)
  if (!(SUPPORTED_EXTENSIONS as readonly string[]).includes(ext)) {
    throw new Error(`Unsupported file type${ext ? ` "${ext}"` : ''}. Choose an MT5 Strategy Tester report (.html, .htm, .xml or .csv).`)
  }
  if (file.size <= 0) throw new Error(`"${file.name}" is empty (0 bytes).`)
  if (file.size > MAX_REPORT_BYTES) throw new Error(`"${file.name}" is too large (${(file.size / 1048576).toFixed(1)} MB). The maximum is 100 MB.`)
}

function messageOf(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error ?? '')
  return message || 'Unknown error'
}

/** Validate, parse and save one report file locally. Throws user-readable errors. */
export async function importReportFile(file: File): Promise<RunPayload> {
  try { validateReportFile(file) } catch (error) { throw new Error(messageOf(error)) }
  let bytes: ArrayBuffer
  try { bytes = await file.arrayBuffer() } catch (error) {
    throw new Error(`Could not read "${file.name}" from this device: ${messageOf(error)}`)
  }
  let run: RunPayload
  try { run = await buildRunFromFile(file.name, bytes) } catch (error) {
    throw new Error(`Could not parse "${file.name}": ${messageOf(error)}`)
  }
  try { await saveUploadedRun(run) } catch (error) {
    throw new Error(`Parsed "${file.name}" but could not save it on this device. ${messageOf(error)}`)
  }
  return run
}
