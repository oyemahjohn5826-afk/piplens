// On-device persistence for browser-imported MT5 runs. Nothing here touches a server.
import type { RunPayload, RunSummary } from '../lib'

export const UPLOAD_DB_NAME = 'piplens-browser-edition'
export const UPLOAD_DB_VERSION = 1
export const UPLOAD_STORE = 'runs'

/** Browser-imported payload ids always carry the `web-` prefix (see engine/mt5 buildRunFromFile). */
export const isUploadedId = (id: string): boolean => String(id).startsWith('web-')

/** Same summary shape as the Python `list_runs()` manifest row. */
export function summarizeRun(run: RunPayload): RunSummary {
  const meta: Record<string, any> = run.metadata ?? {}
  const m: Record<string, any> = run.analytics?.metrics ?? {}
  return {
    id: run.id, name: run.name, strategy: meta.strategy, symbol: meta.symbol, timeframe: meta.timeframe,
    from_date: meta.from_date, to_date: meta.to_date,
    net_profit: m.net_profit, total_return_pct: m.total_return_pct, profit_factor: m.profit_factor,
    trades: m.total_trades, win_rate: m.win_rate, max_dd_pct: m.max_equity_drawdown_pct,
    source: 'uploaded',
  }
}

function unavailable(): Error {
  return new Error('Browser storage (IndexedDB) is not available here, so uploaded reports cannot be saved or loaded.')
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error ?? 'unknown error')
}

function requireIndexedDb(): IDBFactory {
  if (typeof indexedDB === 'undefined' || !indexedDB) throw unavailable()
  return indexedDB
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let request: IDBOpenDBRequest
    try { request = requireIndexedDb().open(UPLOAD_DB_NAME, UPLOAD_DB_VERSION) } catch (error) { reject(error); return }
    request.onupgradeneeded = () => {
      const db = request.result
      if (!db.objectStoreNames.contains(UPLOAD_STORE)) db.createObjectStore(UPLOAD_STORE, { keyPath: 'id' })
    }
    request.onsuccess = () => {
      const db = request.result
      db.onversionchange = () => db.close()
      resolve(db)
    }
    request.onerror = () => reject(request.error ?? new Error('Could not open browser storage.'))
    request.onblocked = () => reject(new Error('Browser storage is blocked by another PipLens tab. Close the other tab and try again.'))
  })
}

function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('Browser storage request failed.'))
  })
}

/** Store the full JSON-safe payload, keyed by run id. Re-importing the same report overwrites its row. */
export async function saveUploadedRun(run: RunPayload): Promise<void> {
  let copy: RunPayload
  try { copy = JSON.parse(JSON.stringify(run)) as RunPayload } catch { throw new Error('This report could not be prepared for browser storage.') }
  if (!copy || typeof copy !== 'object' || typeof copy.id !== 'string' || !copy.id) throw new Error('Cannot save a report without an id.')
  const db = await openDb()
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(UPLOAD_STORE, 'readwrite')
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error ?? new Error('Browser storage write failed.'))
      tx.onabort = () => reject(tx.error ?? new Error('Browser storage write was aborted.'))
      tx.objectStore(UPLOAD_STORE).put(copy)
    })
  } catch (error) {
    const quota = error instanceof DOMException && (error.name === 'QuotaExceededError' || error.name === 'NS_ERROR_DOM_QUOTA_REACHED')
    throw new Error(quota
      ? 'Browser storage is full. Remove an uploaded report (or clear PipLens site data) and try again.'
      : `Could not save the uploaded report in this browser: ${messageOf(error)}`)
  } finally { db.close() }
}

export async function getUploadedRun(id: string): Promise<RunPayload | null> {
  const db = await openDb()
  try {
    const value = await requestResult(db.transaction(UPLOAD_STORE, 'readonly').objectStore(UPLOAD_STORE).get(id))
    return (value as RunPayload | undefined) ?? null
  } catch (error) {
    throw new Error(`Could not read browser storage: ${messageOf(error)}`)
  } finally { db.close() }
}

/** Uploaded runs, newest first (the Python manifest orders by ingested_at DESC). */
export async function listUploadedRunSummaries(): Promise<RunSummary[]> {
  const db = await openDb()
  try {
    const all = await requestResult(db.transaction(UPLOAD_STORE, 'readonly').objectStore(UPLOAD_STORE).getAll()) as RunPayload[]
    return all
      .filter(run => run && typeof run.id === 'string')
      .sort((a, b) => String(b.ingested_at ?? '').localeCompare(String(a.ingested_at ?? '')))
      .map(summarizeRun)
  } catch (error) {
    throw new Error(`Could not read browser storage: ${messageOf(error)}`)
  } finally { db.close() }
}

export async function deleteUploadedRun(id: string): Promise<void> {
  const db = await openDb()
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(UPLOAD_STORE, 'readwrite')
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error ?? new Error('Browser storage delete failed.'))
      tx.onabort = () => reject(tx.error ?? new Error('Browser storage delete was aborted.'))
      tx.objectStore(UPLOAD_STORE).delete(id)
    })
  } catch (error) {
    throw new Error(`Could not delete the uploaded report from this browser: ${messageOf(error)}`)
  } finally { db.close() }
}
