import assert from "node:assert/strict";
import test from "node:test";
import { browserStorage, TOKEN_KEY } from "./storage.js";

function replaceStorage(t, descriptor) {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, ...descriptor });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else delete globalThis.localStorage;
  });
}

test("a browser that blocks storage can still keep and clear the current login", (t) => {
  replaceStorage(t, { get() { throw new DOMException("Blocked", "SecurityError"); } });
  assert.equal(browserStorage.getItem("blocked-login"), null);
  browserStorage.setItem("blocked-login", "session-token");
  assert.equal(browserStorage.getItem("blocked-login"), "session-token");
  browserStorage.removeItem("blocked-login");
  assert.equal(browserStorage.getItem("blocked-login"), null);
});

test("full browser storage does not prevent saving a working session", (t) => {
  replaceStorage(t, { value: {
    getItem: () => null,
    setItem() { throw new DOMException("Full", "QuotaExceededError"); },
    removeItem() {},
  } });
  browserStorage.setItem("full-storage-login", "current-session");
  assert.equal(browserStorage.getItem("full-storage-login"), "current-session");
  browserStorage.removeItem("full-storage-login");
  assert.equal(browserStorage.getItem("full-storage-login"), null);
});

test("existing persisted sessions remain readable", (t) => {
  replaceStorage(t, { value: { getItem: (key) => key === "saved-login" ? "existing-session" : null } });
  assert.equal(browserStorage.getItem("saved-login"), "existing-session");
});

test("a trial keeps credentials, cached cases, and publication jobs separate from the signed-in workspace", t => {
  function makeStorage() {
    const values = Object.create({
      getItem(key) { return Object.hasOwn(this, key) ? this[key] : null; },
      setItem(key, value) { this[key] = String(value); },
      removeItem(key) { delete this[key]; },
    });
    return values;
  }
  const address = { search: "" };
  const session = makeStorage(), local = makeStorage();
  for (const [key, value] of Object.entries({location:address, sessionStorage:session, localStorage:local})) {
    const original = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable:true, value });
    t.after(() => {
      if (original) Object.defineProperty(globalThis, key, original);
      else delete globalThis[key];
    });
  }
  session.setItem(TOKEN_KEY, "account-session");
  session.setItem("xinfu_pdf_publish_job", "account-publication");
  local.setItem("xinfu_rare_packages_old", "legacy-account-cases");
  local.setItem("selection", "account-thread");
  address.search = "?trial=1";
  for (const key of [TOKEN_KEY, "xinfu_pdf_publish_job", "xinfu_rare_packages_old", "selection"]) {
    assert.equal(browserStorage.getItem(key), null);
    browserStorage.setItem(key, "trial-only");
    assert.equal(browserStorage.getItem(key), "trial-only");
  }
  assert.equal(Object.values(local).includes("trial-only"), false);
  browserStorage.clearClinicalSession();
  assert.deepEqual(Object.keys(session).sort(), [TOKEN_KEY, "xinfu_pdf_publish_job"].sort());
  address.search = "";
  assert.equal(browserStorage.getItem(TOKEN_KEY), "account-session");
  assert.equal(browserStorage.getItem("xinfu_pdf_publish_job"), "account-publication");
  assert.equal(browserStorage.getItem("selection"), "account-thread");
  assert.equal(local.getItem("xinfu_rare_packages_old"), "legacy-account-cases");
});
