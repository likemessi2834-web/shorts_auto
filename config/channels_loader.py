"""채널 정본(config/channels.json) 어댑터. 모든 단계는 채널 정보를 이 함수로만 읽는다(T-02).

사용:
    from channels_loader import load_channels, get_channel, get_preset
    ch = get_channel("discovery-shop")          # defaults(ratio·voice)가 합쳐진 채널
    p = get_preset("discovery-shop")            # 기본 프리셋, get_preset(name, "teal-night")로 교체
    yt = ch["youtube"]                          # config/accounts.json의 youtube 설정(account_code로 연결)
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

CONFIG = Path(__file__).resolve().parent
CHANNELS = CONFIG / "channels.json"
ACCOUNTS = CONFIG / "accounts.json"

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
HEX_RE = re.compile(r"^#[0-9A-F]{6}$")
MIN_PRESETS, MAX_PRESETS = 2, 4


class ChannelConfigError(ValueError):
    pass


def _read(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate(data: Dict[str, Any], accounts: Dict[str, Any]) -> None:
    """정본 규칙 검사. 어기면 ChannelConfigError(모든 문제를 한 번에 알린다)."""
    errs: List[str] = []
    codes = {a["account_code"] for a in accounts.get("accounts", [])}
    seen_names, seen_codes = set(), set()
    ratio = data.get("defaults", {}).get("ratio", {})
    if ratio and abs(sum(ratio.values()) - 1.0) > 1e-6:
        errs.append(f"defaults.ratio 합이 1이 아님: {ratio}")
    for ch in data.get("channels", []):
        name = ch.get("channel_name", "")
        if not NAME_RE.match(name):
            errs.append(f"channel_name 형식 오류(영문 소문자·숫자·하이픈): {name!r}")
        if name in seen_names:
            errs.append(f"channel_name 중복: {name}")
        seen_names.add(name)
        code = ch.get("account_code")
        if code not in codes:
            errs.append(f"{name}: account_code {code!r}가 config/accounts.json에 없음")
        if code in seen_codes:
            errs.append(f"{name}: account_code 중복 {code}")
        seen_codes.add(code)
        presets = ch.get("presets", [])
        if not MIN_PRESETS <= len(presets) <= MAX_PRESETS:
            errs.append(f"{name}: 프리셋은 {MIN_PRESETS}~{MAX_PRESETS}개(현재 {len(presets)})")
        ids = [p.get("preset_id") for p in presets]
        if len(ids) != len(set(ids)):
            errs.append(f"{name}: preset_id 중복")
        if ch.get("default_preset") not in ids:
            errs.append(f"{name}: default_preset {ch.get('default_preset')!r}가 presets에 없음")
        for p in presets:
            for key in ("template", "colors", "fonts"):
                if not p.get(key):
                    errs.append(f"{name}/{p.get('preset_id')}: {key} 없음")
            for k, v in (p.get("colors") or {}).items():
                if not HEX_RE.match(str(v)):
                    errs.append(f"{name}/{p.get('preset_id')}: 색 {k}={v!r}는 #RRGGBB(대문자) 형식이 아님")
            if "accent" not in (p.get("colors") or {}):
                errs.append(f"{name}/{p.get('preset_id')}: 보색(accent) 없음")
    if errs:
        raise ChannelConfigError("\n".join(errs))


def load_channels(channels: Optional[Path] = None, accounts: Optional[Path] = None) -> List[Dict[str, Any]]:
    """검사를 통과한 채널 목록. 각 채널에 defaults(ratio·voice)를 채우고 youtube 설정을 붙인다."""
    data, acc = _read(channels or CHANNELS), _read(accounts or ACCOUNTS)
    validate(data, acc)
    yt = {a["account_code"]: a.get("youtube", {}) for a in acc["accounts"]}
    out = []
    for ch in data["channels"]:
        merged = copy.deepcopy(data.get("defaults", {}))
        merged.update(copy.deepcopy(ch))
        merged["youtube"] = yt[ch["account_code"]]
        out.append(merged)
    return out


def get_channel(channel_name: str, **paths: Path) -> Dict[str, Any]:
    for ch in load_channels(**paths):
        if ch["channel_name"] == channel_name:
            return ch
    raise ChannelConfigError(f"채널 없음: {channel_name}")


def get_preset(channel_name: str, preset_id: Optional[str] = None, **paths: Path) -> Dict[str, Any]:
    ch = get_channel(channel_name, **paths)
    pid = preset_id or ch["default_preset"]
    for p in ch["presets"]:
        if p["preset_id"] == pid:
            return p
    raise ChannelConfigError(f"{channel_name}: 프리셋 없음 {pid}")
