"""Interactive Microsoft public-client login. No saved passwords or refresh tokens."""

import json, math, re, secrets, threading, time, uuid, urllib.request, urllib.parse, urllib.error
from dataclasses import dataclass, field
from . import __version__

AUTH = "https://login.microsoftonline.com/consumers/oauth2/v2.0/"
MC = "https://api.minecraftservices.com/"
JOIN = "https://sessionserver.mojang.com/session/minecraft/join"


# Whitelist public error labels. Never pass through a service response body.
AUTH_MESSAGES = {
    "authorization_declined": "微软授权已被拒绝，请核对本人账号和应用名称",
    "access_denied": "授权请求未获批准，请核对账号和应用权限",
    "expired_token": "微软确认本次设备码已过期，请重新登录",
    "bad_verification_code": "微软未识别本次设备码，请关闭旧页面并重新登录",
    "invalid_client": "请核对公开 Client ID 和应用的公共客户端设置",
    "unauthorized_client": "当前应用无权使用此登录方式，请检查公共客户端设置",
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, *, form=None, data=None, token=None):
    headers = {"Accept": "application/json", "User-Agent": f"RestorerStudio/{__version__}"}
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
        headers["x-xbl-contract-version"] = "1"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, body, headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=18) as reply:
            raw = reply.read(2**20)
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read(16384))
        except Exception:
            err = {}
        reason = err.get("error") if isinstance(err, dict) else ""
        if not isinstance(reason, str):
            reason = ""
        if url == AUTH + "token" and reason in (
            "authorization_pending",
            "slow_down",
        ):
            return {"error": reason}
        if url.startswith(AUTH):
            msg = AUTH_MESSAGES.get(reason, "微软未能完成授权，请检查网络、个人账户和应用设置")
        elif url == JOIN:
            msg = "Minecraft 会话验证失败，请重新登录"
        elif url.endswith("login_with_xbox"):
            msg = "Minecraft 登录失败，请检查应用 ID 是否获准访问 Java 版 API"
        elif url.endswith("profile"):
            msg = "未能读取正版 Java 版角色，请检查游戏许可与档案"
        else:
            msg = "Xbox 登录被拒绝，请检查 Xbox 档案及家庭设置"
        raise ValueError(f"{msg}（HTTP {exc.code}）") from None
    except (ValueError, OSError):
        raise ValueError(
            "无法安全连接微软或 Minecraft 服务，请检查网络和系统时间"
        ) from None


@dataclass(frozen=True)
class Profile:
    name: str
    uid: uuid.UUID
    access: str = field(repr=False)
    expiry: float
    session: str = field(default_factory=lambda: secrets.token_hex(16))

    def join(self, digest):
        if self.expiry < time.monotonic():
            raise ValueError("登录已到期，请重新登录")
        request(
            JOIN,
            data=dict(
                accessToken=self.access, selectedProfile=self.uid.hex, serverId=digest
            ),
        )


def exchange(access):
    xbl = request(
        "https://user.auth.xboxlive.com/user/authenticate",
        data=dict(
            Properties=dict(
                AuthMethod="RPS",
                SiteName="user.auth.xboxlive.com",
                RpsTicket="d=" + access,
            ),
            RelyingParty="http://auth.xboxlive.com",
            TokenType="JWT",
        ),
    )
    xsts = request(
        "https://xsts.auth.xboxlive.com/xsts/authorize",
        data=dict(
            Properties=dict(SandboxId="RETAIL", UserTokens=[xbl["Token"]]),
            RelyingParty="rp://api.minecraftservices.com/",
            TokenType="JWT",
        ),
    )
    uhs = xsts["DisplayClaims"]["xui"][0]["uhs"]
    result = request(
        MC + "authentication/login_with_xbox",
        data={"identityToken": "XBL3.0 x=" + uhs + ";" + xsts["Token"]},
    )
    token = result["access_token"]
    player = request(MC + "minecraft/profile", token=token)
    if not re.fullmatch("[A-Za-z0-9_]{1,16}", player["name"]):
        raise ValueError("Java 版角色名称无效")
    return Profile(
        player["name"],
        uuid.UUID(player["id"]),
        token,
        time.monotonic() + min(int(result.get("expires_in", 3600)), 86400) - 60,
    )


# Set this to the project's own approved public application ID for distribution.
APPLICATION_ID = ""


class Account:
    def __init__(self):
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.profile = None
        self.code_deadline = 0
        self.state = dict(stage="idle")

    def snapshot(self):
        with self.lock:
            if self.profile and self.profile.expiry <= time.monotonic():
                self.profile = None
                self.state = dict(stage="idle", message="登录已过期")
            result = dict(self.state, configured=bool(APPLICATION_ID))
            if result["stage"] == "code":
                remaining = math.ceil(self.code_deadline - time.monotonic())
                if remaining <= 0:
                    return dict(stage="waiting", configured=bool(APPLICATION_ID),
                                message="正在确认设备授权结果…")
                result["remaining"] = remaining
            return result

    def require(self, session=None):
        with self.lock:
            self.snapshot()
            if not self.profile or session and self.profile.session != session:
                raise ValueError("请在 Restorer 登录同一正版账号并重新核对预览")
            return self.profile

    def action(self, r):
        with self.lock:
            if r.get("op") == "status":
                return self.snapshot()
            if r.get("op") not in ("login", "logout"):
                raise ValueError("未知账号操作")
            self.cancel.set()
            self.profile = None
            self.state = dict(stage="idle")
            if r["op"] == "login":
                try:
                    appid = str(
                        uuid.UUID(APPLICATION_ID or str(r.get("app", "")).strip())
                    )
                except ValueError:
                    raise ValueError(
                        "请配置 Restorer 已获准使用的公开应用 ID，无需客户端密钥"
                    ) from None
                self.cancel = threading.Event()
                self.state = dict(stage="waiting", message="正在申请一次性验证码…")
                threading.Thread(
                    target=self.flow, args=(appid, self.cancel), daemon=True
                ).start()
            return self.snapshot()

    def flow(self, appid, stop):
        def set_state(**params):
            with self.lock:
                if not stop.is_set():
                    self.code_deadline = params.pop("deadline", 0)
                    self.state = params

        try:
            d = request(
                AUTH + "devicecode",
                form={"client_id": appid, "scope": "XboxLive.signin"},
            )
            duration = min(int(d["expires_in"]), 1200)
            expiry = time.monotonic() + duration
            wait = max(int(d.get("interval", 5)), 5)
            from .via_helper import verification
            entry=verification(d.get("verification_uri","https://www.microsoft.com/devicelogin"))
            if not entry or not re.fullmatch(r"[A-Z0-9-]{6,16}",d["user_code"]):
                raise ValueError("无法识别微软验证地址或设备代码，请重新登录")
            set_state(
                stage="code",route=entry[0],deadline=expiry,
                code=d["user_code"],
                message=f"请在微软官方页面输入验证码，约 {duration//60} 分钟有效。",
            )
            while not stop.wait(wait):
                if time.monotonic() >= expiry:
                    raise ValueError("验证码已过期，请重新登录")
                response = request(
                    AUTH + "token",
                    form={
                        "client_id": appid,
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                        "device_code": d["device_code"],
                    },
                )
                if response.get("error") == "slow_down":
                    wait += 5
                if "access_token" not in response:
                    continue
                if stop.is_set():
                    return
                set_state(
                    stage="waiting", message="正在验证 Xbox 和 Minecraft Java 版角色…"
                )
                player = exchange(response["access_token"])
                with self.lock:
                    if stop.is_set():
                        return
                    self.profile = player
                    set_state(
                        stage="online",
                        name=player.name,
                        message="已登录 · " + player.name,
                    )
                return
        except ValueError as e:
            set_state(
                stage="error",
                message=str(e) if type(e) is ValueError else "微软响应格式异常",
            )
        except Exception:
            set_state(stage="error", message="登录响应缺少角色信息，请稍后重试")
