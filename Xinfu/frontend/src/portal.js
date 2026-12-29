import { browserStorage, isTrialSession, TOKEN_KEY } from "./storage";
import { authApi } from "./api";

const site = document.getElementById("public-site");
const root = document.getElementById("root");
let loginRequested = false;
let dismissLogin;

function isPublicLocation() {
  const anchor = location.hash.slice(1);
  return !anchor || site.contains(document.getElementById(anchor));
}

async function openWorkspace() {
  site.hidden = true;
  site.inert = true;
  document.querySelector('meta[name="theme-color"]').content = "#f5f1ea";
  root.textContent = "正在打开工作台…";
  window.removeEventListener("hashchange", syncLocation);
  site.removeEventListener("click", loginLink);
  document.querySelectorAll("[data-public-style]").forEach(link => { link.disabled = true; });
  window.scrollTo(0, 0);
  window.addEventListener("pagehide", () => { root.hidden = true; }, { once:true });
  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
  });
  try {
    await import("./main.jsx");
  } catch {
    showRetry();
  }
}

function showRetry() {
  const retry = document.createElement("button");
  retry.type = "button";
  retry.textContent = "重新打开";
  retry.onclick = () => location.reload();
  root.replaceChildren("页面加载中断。", retry);
}

async function openLogin(initialError = "") {
  if (loginRequested) return;
  loginRequested = true;
  const trigger = document.activeElement;
  try {
    const { mountLogin } = await import("./Login.jsx");
    if (!loginRequested) return;
    dismissLogin = mountLogin(root, {
      initialError,
      onTrial() {
        const url = new URL(location.href);
        url.searchParams.set("trial", "1");
        if (isPublicLocation() || url.hash === "#login") url.hash = "workbench";
        if (url.href === location.href) location.reload();
        else location.assign(url.href);
      },
      onClose() {
        if (isTrialSession()) {
          const url = new URL(location.href);
          url.searchParams.delete("trial");
          url.hash = "top";
          history.replaceState(null, "", url);
        } else if (!isPublicLocation()) history.replaceState(null, "", location.pathname + location.search);
        closeLogin();
        if (trigger instanceof HTMLElement) trigger.focus();
      },
      onLogin(payload) {
        if (isTrialSession()) {
          const url = new URL(location.href);
          url.searchParams.delete("trial");
          history.replaceState(null, "", url);
        }
        browserStorage.setItem(TOKEN_KEY, payload.access_token);
        if (isPublicLocation() || location.hash === "#login") {
          history.replaceState(null, "", "#workbench");
        }
        closeLogin();
        return openWorkspace();
      },
    });
  } catch {
    loginRequested = false;
    showRetry();
  }
}

function closeLogin() {
  loginRequested = false;
  dismissLogin?.();
  dismissLogin = undefined;
}

function loginLink(event) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  if (!event.target.closest('a[href="#login"]')) return;
  event.preventDefault();
  void openLogin();
}

function syncLocation() {
  if (isPublicLocation()) closeLogin();
  else void openLogin();
}

function enablePublicSite() {
  const scene = document.createElement("script");
  scene.src = "/dusk/scene.js";
  document.head.append(scene);
  site.addEventListener("click", loginLink);
  window.addEventListener("hashchange", syncLocation);
}

async function startTrial() {
  const status = document.getElementById("trial-entry-status");
  site.inert = true;
  status.hidden = false;
  try {
    const { access_token } = await authApi.trial();
    if (!access_token) throw new Error("Missing access token");
    browserStorage.clearClinicalSession();
    browserStorage.setItem(TOKEN_KEY, access_token);
    if (isPublicLocation() || location.hash === "#login") history.replaceState(null, "", "#workbench");
    status.hidden = true;
    await openWorkspace();
  } catch (error) {
    status.hidden = true;
    site.inert = false;
    enablePublicSite();
    await openLogin(error.status === 429 ? "体验人数较多，请稍后重试。" : "暂时无法打开体验工作台，请重试。");
  }
}

if (isTrialSession() && !browserStorage.getItem(TOKEN_KEY)) {
  void startTrial();
} else if ((isTrialSession() || location.hash !== "#top") && browserStorage.getItem(TOKEN_KEY)) {
  void openWorkspace();
} else {
  enablePublicSite();
  syncLocation();
}
