/**
 * 作答录像本地持久化（IndexedDB）。
 *
 * 数据库：teae-records（版本 1），store：recordings（无 keyPath，字符串 key）。
 * key：`${interviewId}-${questionIndex}`。
 * value：{ interviewId, questionIndex, blob, mime, size, duration, transcript, createdAt }。
 * IndexedDB 不可用时全部静默降级（返回 null / 空数组），不抛异常。
 */

const DB_NAME = "teae-records";
const DB_VERSION = 1;
const STORE_NAME = "recordings";

/** 单条录像上限，超过则跳过保存。 */
export const MAX_RECORDING_SIZE = 20 * 1024 * 1024;

let dbPromise = null;

function keyOf(interviewId, questionIndex) {
  return `${interviewId}-${questionIndex}`;
}

function openDatabase() {
  if (typeof indexedDB === "undefined" || !indexedDB) {
    return Promise.resolve(null);
  }
  if (dbPromise) {
    return dbPromise;
  }
  dbPromise = new Promise((resolve) => {
    let request;
    try {
      request = indexedDB.open(DB_NAME, DB_VERSION);
    } catch (_error) {
      resolve(null);
      return;
    }
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME);
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => resolve(null);
    request.onblocked = () => resolve(null);
  });
  return dbPromise;
}

function runTransaction(mode, runner) {
  return openDatabase()
    .then(
      (db) =>
        new Promise((resolve) => {
          if (!db) {
            resolve(null);
            return;
          }
          let transaction;
          try {
            transaction = db.transaction(STORE_NAME, mode);
          } catch (_error) {
            resolve(null);
            return;
          }
          let result = null;
          const done = (value) => {
            result = value;
          };
          try {
            runner(transaction.objectStore(STORE_NAME), done);
          } catch (_error) {
            resolve(null);
            return;
          }
          transaction.oncomplete = () => resolve(result);
          transaction.onerror = () => resolve(null);
          transaction.onabort = () => resolve(null);
        }),
    )
    .catch(() => null);
}

function normalize(value) {
  return value === undefined ? null : value;
}

/**
 * 写入一条录像记录。
 * @returns {Promise<object|null>} 成功返回记录；不可用、数据为空或超过 20MB 返回 null。
 */
export async function saveRecording(interviewId, questionIndex, data = {}) {
  const blob = data && data.blob;
  if (!blob || typeof blob.size !== "number" || blob.size <= 0) {
    return null;
  }
  if (blob.size > MAX_RECORDING_SIZE) {
    return null;
  }
  const quote = (value) => (value === undefined || value === null ? "" : String(value));
  const record = {
    interviewId: quote(interviewId),
    questionIndex: Number(questionIndex),
    blob,
    mime: data.mime || blob.type || "video/webm",
    size: blob.size,
    duration: Number(data.duration) || 0,
    transcript: quote(data.transcript),
    createdAt: data.createdAt || new Date().toISOString(),
  };
  const written = await runTransaction("readwrite", (store, done) => {
    const request = store.put(record, keyOf(record.interviewId, record.questionIndex));
    request.onsuccess = () => done(request.result);
  });
  return written ? record : null;
}

/**
 * 读取指定题目的录像，不存在或不可用时返回 null。
 */
export async function getRecording(interviewId, questionIndex) {
  const value = await runTransaction("readonly", (store, done) => {
    const request = store.get(keyOf(String(interviewId), questionIndex));
    request.onsuccess = () => done(request.result);
  });
  return normalize(value);
}

/**
 * 列出某场面试的全部录像，按题号升序；不可用时返回空数组。
 */
export async function listRecordings(interviewId) {
  const id = String(interviewId);
  const range =
    typeof IDBKeyRange !== "undefined"
      ? IDBKeyRange.bound(`${id}-`, `${id}-\uffff`)
      : null;
  const records = await runTransaction("readonly", (store, done) => {
    const request = range ? store.getAll(range) : store.getAll();
    request.onsuccess = () => done(request.result);
  });
  if (!Array.isArray(records)) {
    return [];
  }
  return records
    .filter((record) => record && String(record.interviewId) === id)
    .sort((a, b) => Number(a.questionIndex) - Number(b.questionIndex));
}

/**
 * 删除某场面试的全部录像；不可用时返回 false。
 */
export async function deleteRecordings(interviewId) {
  const id = String(interviewId);
  const range =
    typeof IDBKeyRange !== "undefined"
      ? IDBKeyRange.bound(`${id}-`, `${id}-\uffff`)
      : null;
  const removed = await runTransaction("readwrite", (store, done) => {
    const request = range ? store.openCursor(range) : store.openCursor();
    // 注：range 为空时退化为遍历整个 store，按 interviewId 过滤。
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) {
        done(true);
        return;
      }
      if (cursor.value && String(cursor.value.interviewId) === id) {
        cursor.delete();
      }
      cursor.continue();
    };
    request.onerror = () => done(false);
  });
  return removed === true;
}

/**
 * 删除全部本地录像（清空面试数据、注销账号时调用）。
 * @returns {Promise<boolean>} 清理成功返回 true，不可用时返回 false。
 */
export async function deleteAllRecordings() {
  const cleared = await runTransaction("readwrite", (store, done) => {
    const request = store.clear();
    request.onsuccess = () => done(true);
    request.onerror = () => done(false);
  });
  return cleared === true;
}

/**
 * 清理超过保留期的本地录像。保留天数由调用方传入（取自后台留存策略 video_days），
 * 默认 30 天只作为拿不到配置时的兜底。
 * @returns {Promise<number>} 实际删除的条数；不可用或无需清理返回 0。
 */
export async function pruneRecordings(maxAgeDays = 30) {
  const cutoff = Date.now() - maxAgeDays * 24 * 60 * 60 * 1000;
  const removed = await runTransaction("readwrite", (store, done) => {
    let count = 0;
    const request = store.openCursor();
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) {
        done(count);
        return;
      }
      const createdAt = cursor.value && cursor.value.createdAt;
      const ts = createdAt ? Date.parse(createdAt) : Number.NaN;
      if (!Number.isNaN(ts) && ts < cutoff) {
        cursor.delete();
        count += 1;
      }
      cursor.continue();
    };
    request.onerror = () => done(count);
  });
  return Number(removed) || 0;
}
