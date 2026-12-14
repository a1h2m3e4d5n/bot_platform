import json
import uuid
from django.conf import settings
from django.db import models

class CrossDbJSONField(models.JSONField):
    def db_type(self, connection):
        if connection.vendor == "microsoft":
            return "nvarchar(max)"
        return super().db_type(connection)



    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        if isinstance(value, (list, dict)):
            return value
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError):
                return value
        return value

class VectorEmbeddingField(models.TextField):
    def db_type(self, connection):
        if connection.vendor == "postgresql":
            return "vector(768)"
        if connection.vendor == "microsoft":
            return "nvarchar(max)"
        return "text"

    def get_prep_value(self, value):
        if value is None:
            return None
        from django.db import connection
        if connection.vendor == "postgresql":
            if isinstance(value, (list, tuple)):
                return "[" + ",".join(str(float(x)) for x in value) + "]"
            return str(value)
        if isinstance(value, (list, tuple)):
            return json.dumps([float(x) for x in value])
        return str(value)

    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        if isinstance(value, list):
            return [float(x) for x in value]
        if isinstance(value, str):
            s = value.strip()
            if s.startswith("[") and s.endswith("]"):
                try:
                    parsed = json.loads(s)
                    if isinstance(parsed, list):
                        return [float(x) for x in parsed]
                except Exception:
                    parts = [p.strip() for p in s[1:-1].split(",") if p.strip()]
                    return [float(p) for p in parts]
        return value



class Organization(models.Model):
    """A customer workspace. All customer-owned data is scoped through this model."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    max_bots = models.PositiveIntegerField(default=1, help_text="Maximum number of bots allowed for this organization.")
    platform_whatsapp_exempt = models.BooleanField(default=False, help_text="Allow this organization to use the platform WhatsApp app even when global access is disabled.")
    platform_whatsapp_bot_limit = models.PositiveIntegerField(default=1, help_text="Maximum bots using the platform WhatsApp app; 0 means unlimited.")
    whatsapp_shared_app_id = models.CharField(max_length=100, null=True, blank=True)
    whatsapp_shared_app_secret_enc = models.TextField(null=True, blank=True)
    whatsapp_shared_verify_token_enc = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name


class Membership(models.Model):
    ROLE_OWNER = "owner"
    ROLE_ADMIN = "admin"
    ROLE_MEMBER = "member"
    ROLE_CHOICES = [
        (ROLE_OWNER, "Owner"),
        (ROLE_ADMIN, "Admin"),
        (ROLE_MEMBER, "Member"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="organization_memberships"
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"], name="uniq_org_user_membership"
            )
        ]
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.user_id} - {self.organization_id} ({self.role})"


class Tenant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="tenants")
    name = models.CharField(max_length=255)
    business_type = models.CharField(max_length=100, default="general")
    language = models.CharField(max_length=20, default="ar")
    is_active = models.BooleanField(default=True)

    system_prompt = models.TextField(
        default="أنت مساعد ذكي ومفيد. أجب بدقة بناءً على قاعدة المعرفة المتوفرة لديك فقط. إذا لم تجد الإجابة، اعتذر بلطف واطلب تحويل العميل لموظف مختص."
    )
    active_workflows = CrossDbJSONField(default=list)
    workflow_config = CrossDbJSONField(default=dict)

    gemini_api_key_enc = models.TextField(null=True, blank=True)
    gemini_model = models.CharField(max_length=100, default="gemini-2.5-flash")

    telegram_bot_token_enc = models.TextField(null=True, blank=True)
    telegram_webhook_secret = models.CharField(max_length=128, null=True, blank=True)
    telegram_enabled = models.BooleanField(default=False)

    whatsapp_access_token_enc = models.TextField(null=True, blank=True)
    whatsapp_phone_number_id = models.CharField(max_length=100, null=True, blank=True)
    whatsapp_verify_token = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_enabled = models.BooleanField(default=False)
    whatsapp_app_mode = models.CharField(
        max_length=20,
        choices=[("platform", "Platform app"), ("own_per_bot", "Customer app per bot"), ("own_shared", "Customer app shared by organization")],
        default="own_per_bot",
    )
    whatsapp_app_id = models.CharField(max_length=100, null=True, blank=True)
    whatsapp_app_secret_enc = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

class KnowledgeSource(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="sources")
    source_type = models.CharField(max_length=50)
    title = models.CharField(max_length=255)
    source_uri = models.TextField(null=True, blank=True)
    status = models.CharField(max_length=50, default="processing")
    error_message = models.TextField(null=True, blank=True)
    chunks_count = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

class KnowledgeChunk(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="chunks")
    source = models.ForeignKey(KnowledgeSource, on_delete=models.CASCADE, related_name="chunks")
    content = models.TextField()
    embedding = VectorEmbeddingField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class Conversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="conversations")
    channel = models.CharField(max_length=50)
    external_user_id = models.CharField(max_length=255, db_index=True)
    user_name = models.CharField(max_length=255, null=True, blank=True)
    messages = CrossDbJSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

class BotActionRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="actions")
    action_type = models.CharField(max_length=50)
    customer_name = models.CharField(max_length=255, null=True, blank=True)
    customer_contact = models.CharField(max_length=255, null=True, blank=True)
    details = CrossDbJSONField(default=dict)
    status = models.CharField(max_length=50, default="pending")
    resolution_note = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class WebhookEvent(models.Model):
    """Provider event receipt used to make webhook handling idempotent."""
    STATUS_RECEIVED = "received"
    STATUS_PROCESSING = "processing"
    STATUS_PROCESSED = "processed"
    STATUS_FAILED = "failed"
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="webhook_events")
    channel = models.CharField(max_length=30)
    external_event_id = models.CharField(max_length=255)
    payload_hash = models.CharField(max_length=64, blank=True, default="")
    message_data = CrossDbJSONField(default=dict, blank=True)
    processing_task_id = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=20, default=STATUS_RECEIVED)
    error_message = models.CharField(max_length=500, blank=True, default="")
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "channel", "external_event_id"], name="uniq_webhook_tenant_channel_event")]
        indexes = [models.Index(fields=["tenant", "channel", "received_at"], name="webhook_tenant_channel_idx")]



class PlatformWhatsAppSettings(models.Model):
    MODE_ALLOW_ONE = "allow_one"
    MODE_ALLOW_ALL = "allow_all"
    MODE_DENY_KEEP = "deny_keep"
    MODE_DENY_STOP = "deny_stop"
    MODE_CHOICES = [
        (MODE_ALLOW_ONE, "Allow one bot per organization"),
        (MODE_ALLOW_ALL, "Allow all bots"),
        (MODE_DENY_KEEP, "Deny all; keep shared service running"),
        (MODE_DENY_STOP, "Deny all; stop shared service for non-exempt organizations"),
    ]
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    access_mode = models.CharField(max_length=20, choices=MODE_CHOICES, default=MODE_DENY_KEEP)
    app_id = models.CharField(max_length=100, null=True, blank=True)
    app_secret_enc = models.TextField(null=True, blank=True)
    verify_token_enc = models.TextField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def current(cls):
        obj, _ = cls.objects.get_or_create(id=1)
        return obj

    def __str__(self):
        return "Platform WhatsApp settings"


class AIUsage(models.Model):
    """Measured Gemini token usage; monetary cost is intentionally not guessed."""
    OP_CHAT = "chat"
    OP_EMBEDDING = "embedding"
    OP_CHOICES = [(OP_CHAT, "Chat"), (OP_EMBEDDING, "Embedding")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="ai_usage")
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="ai_usage")
    operation = models.CharField(max_length=20, choices=OP_CHOICES)
    model = models.CharField(max_length=100)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    total_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "created_at"], name="bot_core_aiu_org_created"),
            models.Index(fields=["tenant", "created_at"], name="bot_core_aiu_tenant_created"),
        ]
