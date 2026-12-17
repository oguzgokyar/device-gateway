"""Webhook'suz doğrudan GitHub Self-Update modülü.

GitHub Releases (`latest`) üzerindeki `device-gateway-bundle.tar.gz` paketini
mevcut sürümle karşılaştırır, güvenli biçimde açar, eski sürümü değiştirir.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import tarfile
from pathlib import Path
from typing import Any, Optional

import httpx

BUNDLE_NAME = "device-gateway-bundle.tar.gz"


def app_root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def get_current_commit(fallback: str = "dev") -> str:
    vf = app_root_dir() / "version.json"
    if vf.is_file():
        try:
            data = json.loads(vf.read_text(encoding="utf-8"))
            if data.get("commit"):
                return str(data["commit"])
        except Exception:
            pass
    return fallback


def _github_headers(token: str = "") -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "device-gateway"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _extract_commit_from_release(release: dict[str, Any]) -> str:
    # Release adı ör: "build-12cf908" veya body içinde "commit: 12cf908"
    name = str(release.get("name") or "")
    if name.startswith("build-") and len(name) >= 12:
        return name.split("build-", 1)[1].strip()[:7]
    body = str(release.get("body") or "")
    for line in body.splitlines():
        if line.lower().startswith("commit:"):
            return line.split(":", 1)[1].strip()[:7]
    return str(release.get("target_commitish") or "")[:7]


def _find_bundle_url(release: dict[str, Any]) -> str:
    for asset in release.get("assets") or []:
        if asset.get("name") == BUNDLE_NAME and asset.get("browser_download_url"):
            return str(asset["browser_download_url"])
    return ""


async def check_github_release(
    repo: str,
    current_commit: str,
    *,
    github_token: str = "",
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    headers = _github_headers(github_token)
    owns = client is None
    hc = client or httpx.AsyncClient(timeout=15.0, follow_redirects=True)
    try:
        resp = await hc.get(f"https://api.github.com/repos/{repo}/releases/tags/latest", headers=headers)
        if resp.status_code == 404:
            # Henüz release oluşmadıysa son commit'i göster
            c_resp = await hc.get(f"https://api.github.com/repos/{repo}/commits/master", headers=headers)
            if c_resp.status_code == 200:
                cd = c_resp.json()
                sha = str(cd.get("sha", ""))[:7]
                msg = str((cd.get("commit") or {}).get("message", "")).splitlines()[0]
                return {
                    "repo": repo,
                    "current_commit": current_commit,
                    "latest_commit": sha,
                    "latest_message": msg,
                    "published_at": (cd.get("commit") or {}).get("committer", {}).get("date", ""),
                    "bundle_url": "",
                    "update_available": False,
                    "note": "Henüz derlenmiş GitHub Release paketi yok. GitHub Actions tamamlandığında otomatik hazır olacaktır.",
                }
            return {
                "repo": repo,
                "current_commit": current_commit,
                "latest_commit": None,
                "bundle_url": "",
                "update_available": False,
                "note": f"GitHub'dan sürüm okunamadı (HTTP {resp.status_code}).",
            }
        if resp.status_code >= 400:
            raise RuntimeError(f"GitHub HTTP {resp.status_code}")

        rel = resp.json()
        latest_commit = _extract_commit_from_release(rel)
        bundle_url = _find_bundle_url(rel)
        body_lines = [ln.strip() for ln in str(rel.get("body") or "").splitlines() if ln.strip()]
        msg = next((ln for ln in body_lines if not ln.lower().startswith("commit:")), str(rel.get("name") or ""))
        same = bool(latest_commit) and current_commit.startswith(latest_commit)
        return {
            "repo": repo,
            "current_commit": current_commit,
            "latest_commit": latest_commit,
            "latest_message": msg,
            "published_at": rel.get("published_at", ""),
            "bundle_url": bundle_url,
            "update_available": bool(bundle_url) and not same,
            "note": "" if bundle_url else f"Release içinde {BUNDLE_NAME} bulunamadı.",
        }
    finally:
        if owns:
            await hc.aclose()


def extract_bundle_safely(tar_bytes: bytes, target_dir: Path, *, commit: str = "") -> Path:
    """Tarball'ı path-traversal kontrolüyle staging'e açar, doğrular ve eski sürümle değiştirir."""
    target_dir = target_dir.resolve()
    staging = target_dir.parent / f"{target_dir.name}.staging"
    backup = target_dir.parent / f"{target_dir.name}.bak"

    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)

    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
            for member in tf.getmembers():
                member_path = (staging / member.name).resolve()
                if not str(member_path).startswith(str(staging)):
                    raise ValueError(f"Güvensiz arşiv yolu reddedildi: {member.name}")
            tf.extractall(staging)

        if not (staging / "gateway" / "main.py").is_file():
            raise ValueError("Geçersiz güncelleme paketi: gateway/main.py bulunamadı")

        if commit and not (staging / "version.json").is_file():
            (staging / "version.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")

        if backup.exists():
            shutil.rmtree(backup)
        if target_dir.exists():
            os.replace(target_dir, backup)
        os.replace(staging, target_dir)
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return target_dir
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if backup.exists() and not target_dir.exists():
            os.replace(backup, target_dir)
        raise


async def apply_github_update(
    repo: str,
    target_dir: Path,
    current_commit: str,
    *,
    force: bool = False,
    github_token: str = "",
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    info = await check_github_release(repo, current_commit, github_token=github_token, client=client)
    if not info.get("bundle_url"):
        raise RuntimeError(info.get("note") or "İndirilebilir güncelleme paketi bulunamadı")
    if not info["update_available"] and not force:
        return {"updated": False, "message": "Uygulama zaten güncel.", **info}

    headers = _github_headers(github_token)
    owns = client is None
    hc = client or httpx.AsyncClient(timeout=60.0, follow_redirects=True)
    try:
        resp = await hc.get(info["bundle_url"], headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError(f"Paket indirilemedi (HTTP {resp.status_code})")
        extract_bundle_safely(resp.content, target_dir, commit=info.get("latest_commit") or "")
        return {
            "updated": True,
            "message": f"Güncellendi ({current_commit} → {info.get('latest_commit')}). Uygulama yeniden başlatılıyor...",
            **info,
        }
    finally:
        if owns:
            await hc.aclose()
