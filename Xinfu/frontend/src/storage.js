export const TOKEN_KEY = "xinfu_auth_token";
const memory = new Map();
const trialPrefix = "xinfu_trial:";
const clinicalKey = key => /^(xinfu_auth_token$|xinfu_pdf_publish_job$|xinfu_threads_v2_|xinfu_rare_packages_)/.test(key);

export function isTrialSession() {
  return new URLSearchParams(globalThis.location?.search).get("trial") === "1";
}

function storageKey(key) {
  return isTrialSession() ? trialPrefix + key : key;
}

export const browserStorage = {
  getItem(key) {
    const stored = storageKey(key);
    try {
      if (isTrialSession()) return memory.get(stored) ?? globalThis.sessionStorage.getItem(stored);
      if (clinicalKey(key)) {
        if (memory.has(key)) return memory.get(key);
        const active = globalThis.sessionStorage.getItem(key);
        if (active !== null) return active;
        const old = globalThis.localStorage.getItem(key);
        if (old !== null) {
          globalThis.sessionStorage.setItem(key, old);
          globalThis.localStorage.removeItem(key);
        }
        return old;
      }
      return globalThis.localStorage.getItem(key) ?? memory.get(key) ?? null;
    } catch { return memory.get(stored) ?? null; }
  },
  setItem(key, value) {
    const stored = storageKey(key);
    memory.set(stored, String(value));
    try {
      (isTrialSession() || clinicalKey(key) ? globalThis.sessionStorage : globalThis.localStorage).setItem(stored, String(value));
    } catch { /* Full or restricted storage keeps the current in-memory value. */ }
  },
  removeItem(key) {
    const stored = storageKey(key);
    memory.delete(stored);
    for (const store of isTrialSession() ? ["sessionStorage"] : ["sessionStorage", "localStorage"]) {
      try { globalThis[store]?.removeItem(stored); } catch { /* Restricted storage. */ }
    }
  },
  clearClinicalSession() {
    const keys = new Set(memory.keys());
    try { Object.keys(globalThis.sessionStorage).forEach(key=>keys.add(key)); } catch { /* Restricted storage. */ }
    for (const key of keys) {
      if (isTrialSession()) {
        if (key.startsWith(trialPrefix)) this.removeItem(key.slice(trialPrefix.length));
      } else if (clinicalKey(key)) this.removeItem(key);
    }
  }
};
