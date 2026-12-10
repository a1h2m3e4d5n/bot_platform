import time
import httpx
from django.core.management.base import BaseCommand
from bot_core.models import Tenant
from bot_core.security import decrypt_secret
from bot_core.services.bot_engine import handle_incoming_message


class Command(BaseCommand):
    help = "Run Telegram long polling for enabled tenants in local development"

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval",
            type=float,
            default=2.0,
            help="Polling loop sleep interval in seconds when idle",
        )

    def handle(self, *args, **options):
        interval = options["interval"]
        offsets = {}

        self.stdout.write(
            self.style.SUCCESS("Starting Telegram Polling for local testing... (Press Ctrl+C to stop)")
        )

        while True:
            tenants = list(Tenant.objects.filter(is_active=True, telegram_enabled=True))
            if not tenants:
                time.sleep(interval)
                continue

            for tenant in tenants:
                bot_token = decrypt_secret(tenant.telegram_bot_token_enc)
                if not bot_token:
                    continue

                tid = str(tenant.id)
                offset = offsets.get(tid)
                params = {"timeout": 10}
                if offset is not None:
                    params["offset"] = offset

                try:
                    with httpx.Client(timeout=20.0) as client:
                        resp = client.get(
                            f"https://api.telegram.org/bot{bot_token}/getUpdates",
                            params=params,
                        )
                        data = resp.json()

                    if not data.get("ok"):
                        continue

                    for upd in data.get("result", []):
                        upd_id = upd.get("update_id")
                        if upd_id is not None:
                            offsets[tid] = upd_id + 1

                        message = upd.get("message") or {}
                        text = message.get("text")
                        chat = message.get("chat") or {}
                        chat_id = chat.get("id")
                        if not text or chat_id is None:
                            continue

                        first_name = (message.get("from") or {}).get("first_name", "")
                        bot_res = handle_incoming_message(
                            tenant_id=tenant.id,
                            channel="telegram",
                            external_user_id=str(chat_id),
                            user_message=text,
                            user_name=first_name,
                        )

                        with httpx.Client(timeout=15.0) as client:
                            client.post(
                                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                                json={"chat_id": chat_id, "text": bot_res["reply"]},
                            )
                except KeyboardInterrupt:
                    self.stdout.write(self.style.WARNING("\nStopped Telegram Polling."))
                    return
                except Exception as exc:
                    self.stderr.write(f"[Tenant {tenant.name}] Polling error: {exc}")

            time.sleep(interval)
