"""Separate the clinical serving process from the public knowledge importer."""
import ipaddress
import os
from urllib.parse import urlsplit


def hospital_mode():
    return os.getenv("XINFU_NETWORK_MODE", "hospital") != "development"


def test_auth_disabled():
    return not hospital_mode() and os.getenv("DERMAGUARD_AUTH_DISABLED") == "1"


def hospital_endpoint(value):
    url = urlsplit(value)
    if url.username or url.password or url.query or url.fragment or not url.hostname:
        raise ValueError("院内服务地址配置无效")
    try:
        addr = ipaddress.ip_address(url.hostname)
    except ValueError:
        if url.hostname != "localhost":
            raise ValueError("院内服务请配置固定内网 IP") from None
        addr = ipaddress.ip_address("127.0.0.1")
    networks = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"]
    if not (addr.is_loopback or any(addr in ipaddress.ip_network(n) for n in networks)):
        raise ValueError("服务端点须位于院内网络")
    if url.scheme != "https" and not (addr.is_loopback and url.scheme == "http"):
        raise ValueError("院内跨主机连接需要 HTTPS")
    return value.rstrip("/")


def local_model():
    if os.getenv("XINFU_QUERY_LLM_MODEL"):
        from backend.app.services.knowledge.light_roles import role_endpoint
        return role_endpoint("query")
    url, model = os.getenv("XINFU_LOCAL_LLM_URL", ""), os.getenv("XINFU_LOCAL_LLM_MODEL", "")
    if not url or not model:
        return None
    return hospital_endpoint(url), model, os.getenv("XINFU_LOCAL_LLM_TOKEN", "") or "local"


def intranet_post(url, **kwargs):
    import requests
    with requests.Session() as session:
        session.trust_env = False
        return session.post(hospital_endpoint(url), allow_redirects=False, **kwargs)
