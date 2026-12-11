import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor

from common import commonService
from common.LNG import G, set_context_lang
from controller.baseController import BaseHandler, cookieName
from mapper import webhookMapper
from service.syncJob import jobService
from service.system import userService, webhookService


class WebhookAdmin(BaseHandler):
    """Authenticated configuration surface; HTTP writes stay on the Tornado IOLoop."""

    executor = ThreadPoolExecutor(1)

    def _get_data(self):
        job_list = jobService.getJobList({})
        jobs = job_list.get("dataList", job_list) if isinstance(job_list, dict) else job_list
        return {
            "config": webhookService.get_public_config(),
            "jobs": jobs,
            "audit": webhookMapper.get_audit(50),
        }

    def _save_data(self, req):
        webhookService.save_config(req.get("enabled"), req.get("allowedJobIds"))
        return webhookService.get_public_config()

    def _rotate_data(self):
        token = webhookService.generate_token(rotated=True)
        return {"token": token, "config": webhookService.get_public_config()}

    async def _run(self, work):
        """Authenticate and respond on the IOLoop; move only blocking work to executor."""
        self.set_header('Content-Type', 'application/json; charset=UTF-8')
        lang = self.request.headers.get("Accept-Language")
        set_context_lang(lang)
        try:
            user = self.get_signed_cookie(cookieName)
            if user is None:
                self.clear_cookie(cookieName)
                self.set_status(401)
                self.write(commonService.result_map(G('sign_in'), 401))
                return
            c_user = json.loads(user)
            true_user = await asyncio.wrap_future(
                self.executor.submit(userService.getUser, c_user['id'], None)
            )
            if ('passwd' not in c_user or 'userName' not in c_user
                    or true_user['passwd'] != c_user['passwd']
                    or true_user['userName'] != c_user['userName']):
                self.clear_cookie(cookieName)
                self.set_status(401)
                self.write(commonService.result_map(G('login_expired'), 401))
                return
            req = commonService.get_post_data(self)
            if not isinstance(req, dict):
                raise ValueError("请求内容必须是 JSON 对象")
            result = await asyncio.wrap_future(self.executor.submit(work, req))
            self.write(commonService.result_map(result))
        except (ValueError, UnicodeDecodeError) as exc:
            self.set_status(400)
            message = ("请求内容必须是有效的 JSON 对象"
                       if isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError))
                       else str(exc))
            self.write(commonService.result_map(message, 400))
        except Exception as exc:
            logging.getLogger().exception(exc)
            self.set_status(500)
            self.write(commonService.result_map("自动触发配置处理失败，请检查服务日志", 500))

    async def get(self):
        await self._run(lambda _req: self._get_data())

    async def post(self):
        await self._run(self._save_data)

    async def put(self):
        _set_no_store_headers(self)
        await self._run(lambda _req: self._rotate_data())


class WebhookTokenReveal(WebhookAdmin):
    """Explicit, administrator-authenticated token reveal endpoint."""

    async def _method_not_allowed(self):
        _set_no_store_headers(self)
        self.set_status(405)
        self.finish()

    async def get(self):
        await self._method_not_allowed()

    async def post(self):
        _set_no_store_headers(self)
        await self._run(lambda _req: {"token": webhookService.reveal_reusable_token()})

    async def put(self):
        await self._method_not_allowed()

    async def delete(self):
        await self._method_not_allowed()

    async def patch(self):
        await self._method_not_allowed()

    async def head(self):
        await self._method_not_allowed()

    async def options(self):
        await self._method_not_allowed()


class WebhookLegacyTokenRevoke(WebhookAdmin):
    """Explicit endpoint to revoke the legacy hash-only credential."""

    async def _method_not_allowed(self):
        _set_no_store_headers(self)
        self.set_status(405)
        self.finish()

    async def get(self):
        await self._method_not_allowed()

    async def post(self):
        await self._method_not_allowed()

    async def put(self):
        await self._method_not_allowed()

    async def delete(self):
        _set_no_store_headers(self)
        await self._run(lambda _req: webhookService.revoke_legacy_token())

    async def patch(self):
        await self._method_not_allowed()

    async def head(self):
        await self._method_not_allowed()

    async def options(self):
        await self._method_not_allowed()


def _set_no_store_headers(handler):
    handler.set_header("Cache-Control", "no-store, no-cache, must-revalidate, private")
    handler.set_header("Pragma", "no-cache")
    handler.set_header("Expires", "0")
