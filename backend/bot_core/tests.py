from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone
from datetime import timedelta
from rest_framework.authtoken.models import Token
import hashlib
import hmac
import json
from rest_framework.test import APIClient

from bot_core.models import Organization, Membership, Tenant, PlatformWhatsAppSettings, KnowledgeSource, KnowledgeChunk, AIUsage, WebhookEvent, BotActionRecord
from bot_core.security import validate_public_http_url, encrypt_secret


class HealthCheckTests(TestCase):
    def test_health_endpoint_reports_database_connection(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "healthy")
        self.assertEqual(response.json()["database"], "connected")

    def test_database_engine_is_not_sqlite(self):
        self.assertNotEqual(connection.vendor, "sqlite")


class AuthenticationTests(TestCase):
    def setUp(self):
        self.password = "Test-Only-Password-123!"
        self.user = get_user_model().objects.create_user(
            username="ci-user",
            email="ci-user@example.test",
            password=self.password,
        )

    def test_login_returns_api_token(self):
        response = self.client.post(
            "/api/v1/auth/login",
            data={"email": self.user.email, "password": self.password},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json().get("access_token"))
        self.assertIn("user", response.json())

    @override_settings(API_TOKEN_MAX_AGE_DAYS=30)
    def test_login_rotates_existing_api_token(self):
        old_token = Token.objects.create(user=self.user)
        response = self.client.post(
            "/api/v1/auth/login",
            data={"email": self.user.email, "password": self.password},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.json()["access_token"], old_token.key)
        self.assertFalse(Token.objects.filter(key=old_token.key).exists())

    @override_settings(API_TOKEN_MAX_AGE_DAYS=30)
    def test_expired_api_token_is_rejected_and_revoked(self):
        token = Token.objects.create(user=self.user)
        Token.objects.filter(pk=token.pk).update(created=timezone.now() - timedelta(days=31))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = client.get("/api/v1/auth/me")
        self.assertEqual(response.status_code, 401)
        self.assertFalse(Token.objects.filter(pk=token.pk).exists())

    def test_invalid_password_is_rejected(self):
        response = self.client.post(
            "/api/v1/auth/login",
            data={"email": self.user.email, "password": "incorrect"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 401)

    def test_registration_creates_isolated_organization_owner(self):
        response = self.client.post(
            "/api/v1/auth/register",
            data={
                "email": "new-owner@example.test",
                "organization_name": "New Customer",
                "password": "Very-Strong-Test-Password-987!",
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        user = get_user_model().objects.get(email="new-owner@example.test")
        membership = Membership.objects.get(user=user)
        self.assertEqual(membership.role, Membership.ROLE_OWNER)
        self.assertTrue(response.json().get("access_token"))

    def test_registration_rejects_duplicate_email(self):
        response = self.client.post(
            "/api/v1/auth/register",
            data={
                "email": self.user.email,
                "organization_name": "Duplicate",
                "password": "Very-Strong-Test-Password-987!",
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)


class TenantIsolationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.customer_a = User.objects.create_user(
            username="customer-a@example.test",
            email="customer-a@example.test",
            password="Test-Only-Password-123!",
        )
        self.customer_b = User.objects.create_user(
            username="customer-b@example.test",
            email="customer-b@example.test",
            password="Test-Only-Password-123!",
        )
        self.org_a = Organization.objects.create(name="Customer A")
        self.org_b = Organization.objects.create(name="Customer B")
        Membership.objects.create(
            organization=self.org_a, user=self.customer_a, role=Membership.ROLE_OWNER
        )
        Membership.objects.create(
            organization=self.org_b, user=self.customer_b, role=Membership.ROLE_OWNER
        )
        self.tenant_a = Tenant.objects.create(organization=self.org_a, name="Bot A")
        self.tenant_b = Tenant.objects.create(organization=self.org_b, name="Bot B")
        self.client = APIClient()
        self.client.force_authenticate(self.customer_a)

    def test_customer_sees_only_own_tenants(self):
        response = self.client.get("/api/v1/tenants/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.json()], [str(self.tenant_a.id)])

    def test_customer_cannot_read_another_customers_tenant(self):
        response = self.client.get(f"/api/v1/tenants/{self.tenant_b.id}")
        self.assertEqual(response.status_code, 404)

    def test_customer_cannot_create_account_for_another_customer(self):
        response = self.client.post(
            "/api/v1/admin/accounts",
            data={
                "email": "intruder@example.test",
                "organization_name": "Intruder",
                "password": "Very-Strong-Test-Password-987!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(get_user_model().objects.filter(email="intruder@example.test").exists())

    def test_customer_can_create_tenant_only_in_own_organization(self):
        self.org_a.max_bots = 2
        self.org_a.save(update_fields=["max_bots"])
        response = self.client.post(
            "/api/v1/tenants/",
            data={"name": "Bot A2"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["organization_id"], str(self.org_a.id))

    def test_customer_cannot_exceed_default_one_bot_limit(self):
        response = self.client.post("/api/v1/tenants/", data={"name": "Second Bot"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json().get("code"), "bot_limit_reached")
        self.assertEqual(Tenant.objects.filter(organization=self.org_a).count(), 1)



class PlatformAdministrationTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="platform@example.test",
            email="platform@example.test",
            password="Test-Only-Password-123!",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_platform_admin_can_create_customer_account_and_first_bot(self):
        response = self.client.post(
            "/api/v1/admin/accounts",
            data={
                "email": "created-customer@example.test",
                "organization_name": "Created Customer",
                "password": "Very-Strong-Test-Password-987!",
                "tenant_name": "Customer First Bot",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        user = get_user_model().objects.get(email="created-customer@example.test")
        membership = Membership.objects.get(user=user)
        self.assertEqual(membership.role, Membership.ROLE_OWNER)
        self.assertEqual(Tenant.objects.filter(organization=membership.organization).count(), 1)

    def test_platform_admin_can_list_customer_organizations(self):
        response = self.client.get("/api/v1/admin/accounts")
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), list)


class SecurityHardeningTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username="security-admin", email="security-admin@example.test", password="Test-Only-Password-123!")
        self.customer = User.objects.create_user(username="secure-customer", email="secure-customer@example.test", password="Test-Only-Password-123!")
        self.organization = Organization.objects.create(name="Secure Org")
        Membership.objects.create(organization=self.organization, user=self.customer, role=Membership.ROLE_OWNER)
        self.tenant = Tenant.objects.create(
            organization=self.organization, name="Secure Bot", whatsapp_enabled=True,
            whatsapp_access_token_enc="encrypted-placeholder", whatsapp_app_mode="own_per_bot",
            whatsapp_app_secret_enc=encrypt_secret("test-meta-secret"),
        )
        self.client = APIClient()

    def test_platform_admin_can_raise_customer_bot_limit(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(f"/api/v1/admin/accounts/{self.organization.id}", {"max_bots": 3}, format="json")
        self.assertEqual(response.status_code, 200)
        self.organization.refresh_from_db()
        self.assertEqual(self.organization.max_bots, 3)

    def test_non_admin_cannot_change_customer_bot_limit(self):
        self.client.force_authenticate(self.customer)
        response = self.client.patch(f"/api/v1/admin/accounts/{self.organization.id}", {"max_bots": 3}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_private_network_urls_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_public_http_url("http://127.0.0.1/admin")
        with self.assertRaises(ValueError):
            validate_public_http_url("http://169.254.169.254/latest/meta-data/")


    def test_telegram_webhook_rejects_missing_or_invalid_secret(self):
        self.tenant.telegram_enabled = True
        self.tenant.telegram_bot_token_enc = "encrypted-placeholder"
        self.tenant.telegram_webhook_secret = "expected-secret"
        self.tenant.save()
        response = self.client.generic("POST", f"/api/v1/webhooks/telegram/{self.tenant.id}", b'{"message": {}}', content_type="application/json")
        self.assertEqual(response.status_code, 403)

    @override_settings(META_APP_SECRET="test-meta-secret")
    def test_whatsapp_webhook_rejects_invalid_signature(self):
        payload = json.dumps({"entry": [{"changes": [{"value": {"messages": []}}]}]}).encode()
        response = self.client.generic("POST", f"/api/v1/webhooks/whatsapp/{self.tenant.id}", payload, content_type="application/json")
        self.assertEqual(response.status_code, 403)

    @override_settings(META_APP_SECRET="test-meta-secret")
    def test_whatsapp_webhook_accepts_valid_signature(self):
        payload = json.dumps({"entry": [{"changes": [{"value": {"messages": []}}]}]}).encode()
        signature = "sha256=" + hmac.new(b"test-meta-secret", payload, hashlib.sha256).hexdigest()
        response = self.client.generic("POST", f"/api/v1/webhooks/whatsapp/{self.tenant.id}", payload, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=signature)
        self.assertEqual(response.status_code, 200)


class PlatformWhatsAppAccessTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="wa-admin", email="wa-admin@example.test", password="Test-Only-Password-123!")
        self.customer = get_user_model().objects.create_user(username="wa-customer", email="wa-customer@example.test", password="Test-Only-Password-123!")
        self.organization = Organization.objects.create(name="WhatsApp Customer")
        Membership.objects.create(organization=self.organization, user=self.customer, role=Membership.ROLE_OWNER)
        self.tenant = Tenant.objects.create(organization=self.organization, name="WA Bot")
        self.client = APIClient()

    def test_platform_app_is_not_granted_by_default(self):
        self.client.force_authenticate(self.customer)
        response = self.client.put(
            f"/api/v1/tenants/{self.tenant.id}/secrets",
            {"whatsapp_app_mode": "platform"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_platform_admin_can_enable_global_access_after_configuring_secrets(self):
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            "/api/v1/admin/whatsapp-platform",
            {"access_mode": "allow_one", "app_secret": "test-platform-secret", "verify_token": "test-platform-verify"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.client.force_authenticate(self.customer)
        response = self.client.put(
            f"/api/v1/tenants/{self.tenant.id}/secrets",
            {"whatsapp_app_mode": "platform"}, format="json"
        )
        self.assertEqual(response.status_code, 200)


    def test_customer_can_save_shared_meta_app_for_all_organization_bots(self):
        self.client.force_authenticate(self.customer)
        response = self.client.put(
            "/api/v1/organizations/whatsapp-app",
            {
                "organization_id": str(self.organization.id),
                "app_id": "123456789",
                "app_secret": "customer-app-secret",
                "verify_token": "customer-verify-token",
                "apply_to_all_bots": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.whatsapp_app_mode, "own_shared")
        self.organization.refresh_from_db()
        self.assertTrue(self.organization.whatsapp_shared_app_secret_enc)

    def test_platform_admin_can_create_permanent_organization_exception(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f"/api/v1/admin/accounts/{self.organization.id}",
            {"platform_whatsapp_exempt": True, "platform_whatsapp_bot_limit": 0},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.organization.refresh_from_db()
        self.assertTrue(self.organization.platform_whatsapp_exempt)
        self.assertEqual(self.organization.platform_whatsapp_bot_limit, 0)


class AIEnginePhase3Tests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="ai-owner", email="ai-owner@example.test",
            password="Test-Only-Password-123!",
        )
        self.organization = Organization.objects.create(name="AI Organization")
        Membership.objects.create(
            organization=self.organization, user=self.user, role=Membership.ROLE_OWNER
        )
        self.tenant = Tenant.objects.create(organization=self.organization, name="AI Bot")
        self.source = KnowledgeSource.objects.create(
            tenant=self.tenant, source_type="text", title="سياسة المتجر", status="ready"
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_knowledge_search_does_not_return_unrelated_chunks(self):
        from bot_core.services.knowledge_service import search_tenant_knowledge
        KnowledgeChunk.objects.create(
            tenant=self.tenant, source=self.source,
            content="سياسة الاستبدال خلال سبعة أيام",
            embedding=None,
        )
        KnowledgeChunk.objects.create(
            tenant=self.tenant, source=self.source,
            content="طريقة صيانة محرك السيارة",
            embedding=None,
        )
        results = search_tenant_knowledge(
            self.tenant.id, query_embedding=None,
            query_text="ما هي سياسة الاستبدال؟", top_k=4
        )
        self.assertEqual(len(results), 1)
        self.assertIn("الاستبدال", results[0].content)

    def test_ai_usage_endpoint_is_scoped_to_tenant(self):
        AIUsage.objects.create(
            organization=self.organization, tenant=self.tenant,
            operation=AIUsage.OP_CHAT, model="gemini-2.5-flash",
            prompt_tokens=100, completion_tokens=25, total_tokens=125,
        )
        response = self.client.get(f"/api/v1/tenants/{self.tenant.id}/ai-usage")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total_tokens"], 125)
        self.assertIsNone(response.json()["cost"])

    def test_message_size_is_bounded_before_model_call(self):
        from bot_core.services.bot_engine import handle_incoming_message
        result = handle_incoming_message(
            tenant_id=self.tenant.id, channel="test",
            external_user_id="customer-1", user_message="x" * 4001,
        )
        self.assertIn("طويلة جداً", result["reply"])


class WorkflowAndIdempotencyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="workflow-owner", email="workflow-owner@example.test",
            password="Test-Only-Password-123!",
        )
        self.organization = Organization.objects.create(name="Workflow Org")
        Membership.objects.create(organization=self.organization, user=self.user, role=Membership.ROLE_OWNER)
        self.tenant = Tenant.objects.create(organization=self.organization, name="Workflow Bot")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_webhook_event_claim_is_idempotent(self):
        from bot_core.views import claim_webhook_event
        message_data = {"external_user_id": "123", "chat_id": "123", "user_message": "مرحبا", "user_name": "Test"}
        first, first_created = claim_webhook_event(
            self.tenant, "telegram", "update-123", b"payload", message_data
        )
        second, second_created = claim_webhook_event(
            self.tenant, "telegram", "update-123", b"payload", message_data
        )
        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first.id, second.id)
        self.assertEqual(first.message_data["user_message"], "مرحبا")
        self.assertEqual(WebhookEvent.objects.filter(tenant=self.tenant).count(), 1)

    def test_webhook_event_can_be_requeued_if_broker_was_unavailable(self):
        from bot_core.views import claim_webhook_event
        event = WebhookEvent.objects.create(
            tenant=self.tenant, channel="telegram", external_event_id="retry-1",
            status=WebhookEvent.STATUS_FAILED,
            error_message="Redis unavailable",
        )
        event, created = claim_webhook_event(
            self.tenant, "telegram", "retry-1", b"retry", {"user_message": "مرحبا", "external_user_id": "1"}
        )
        self.assertTrue(created)
        self.assertEqual(event.status, WebhookEvent.STATUS_RECEIVED)
        self.assertEqual(event.message_data["user_message"], "مرحبا")

    def test_failed_processing_event_is_not_automatically_replayed(self):
        from bot_core.views import claim_webhook_event
        event = WebhookEvent.objects.create(
            tenant=self.tenant, channel="telegram", external_event_id="processed-fail-1",
            status=WebhookEvent.STATUS_FAILED, processing_task_id="celery-task-1",
        )
        same_event, created = claim_webhook_event(
            self.tenant, "telegram", "processed-fail-1", b"retry", {"user_message": "مرحبا"}
        )
        self.assertFalse(created)
        self.assertEqual(same_event.id, event.id)

    def test_tenant_manager_can_confirm_and_complete_action(self):
        action = BotActionRecord.objects.create(tenant=self.tenant, action_type="order", details={"items_summary": "Book x1"})
        response = self.client.patch(
            f"/api/v1/tenants/{self.tenant.id}/actions/{action.id}",
            {"status": "confirmed", "resolution_note": "تم التأكيد هاتفياً"}, format="json",
        )
        self.assertEqual(response.status_code, 200)
        action.refresh_from_db()
        self.assertEqual(action.status, "confirmed")
        self.assertEqual(action.resolution_note, "تم التأكيد هاتفياً")

    def test_closed_action_cannot_be_reopened(self):
        action = BotActionRecord.objects.create(tenant=self.tenant, action_type="booking", status="completed")
        response = self.client.patch(
            f"/api/v1/tenants/{self.tenant.id}/actions/{action.id}",
            {"status": "confirmed"}, format="json",
        )
        self.assertEqual(response.status_code, 409)
