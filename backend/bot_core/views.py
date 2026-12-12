import os
import uuid
import json
import httpx
import hashlib
import hmac
import secrets

from django.http import JsonResponse, HttpResponse
from django.db import connection, transaction, IntegrityError, IntegrityError
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.conf import settings
from django.utils import timezone
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, permission_classes, parser_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework import status
from rest_framework.throttling import AnonRateThrottle
from rest_framework.authtoken.models import Token

from bot_core.models import (
    Tenant, Organization, Membership, KnowledgeSource, Conversation, BotActionRecord, PlatformWhatsAppSettings, AIUsage, WebhookEvent, WebhookEvent
)
from bot_core.security import encrypt_secret, decrypt_secret, mask_secret, validate_public_http_url
from bot_core.tasks import process_knowledge_source_task
from bot_core.services.bot_engine import handle_incoming_message


class LoginRateThrottle(AnonRateThrottle):
    scope = "login"


class RegisterRateThrottle(AnonRateThrottle):
    scope = "register"


def health_check(request):
    """Readiness endpoint: report healthy only when the database is reachable."""
    try:
        connection.ensure_connection()
    except Exception:
        return JsonResponse({"status": "unhealthy", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "healthy", "database": "connected"})


def serialize_user(user):
    memberships = Membership.objects.select_related("organization").filter(user=user)
    return {
        "id": user.pk,
        "email": user.email,
        "username": user.username,
        "is_platform_admin": bool(user.is_superuser),
        "organizations": [
            {
                "id": str(m.organization_id),
                "name": m.organization.name,
                "role": m.role,
                "bot_limit": m.organization.max_bots,
                "bot_count": m.organization.tenants.count(),
                "platform_whatsapp_allowed": platform_whatsapp_allowed(m.organization),
                "platform_whatsapp_bot_limit": platform_whatsapp_limit(m.organization),
            }
            for m in memberships
        ],
    }


def whatsapp_webhook_url(tenant):
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    if tenant.whatsapp_app_mode == "platform":
        return f"{base}/api/v1/webhooks/whatsapp/platform"
    if tenant.whatsapp_app_mode == "own_shared":
        return f"{base}/api/v1/webhooks/whatsapp/organization/{tenant.organization_id}"
    return f"{base}/api/v1/webhooks/whatsapp/{tenant.id}"


def platform_whatsapp_allowed(organization):
    config = PlatformWhatsAppSettings.current()
    return bool(organization.platform_whatsapp_exempt or config.access_mode in (PlatformWhatsAppSettings.MODE_ALLOW_ONE, PlatformWhatsAppSettings.MODE_ALLOW_ALL))


def platform_whatsapp_limit(organization):
    config = PlatformWhatsAppSettings.current()
    if config.access_mode == PlatformWhatsAppSettings.MODE_ALLOW_ONE:
        return 1
    if config.access_mode == PlatformWhatsAppSettings.MODE_ALLOW_ALL:
        return 0
    if organization.platform_whatsapp_exempt:
        return organization.platform_whatsapp_bot_limit
    return 0


def platform_tenant_allowed(tenant):
    if not platform_whatsapp_allowed(tenant.organization):
        return False
    limit = platform_whatsapp_limit(tenant.organization)
    if not limit:
        return True
    eligible = Tenant.objects.filter(
        organization=tenant.organization, whatsapp_app_mode="platform", whatsapp_enabled=True
    ).order_by("created_at", "id").values_list("id", flat=True)[:limit]
    return tenant.id in eligible


def verify_meta_signature(request, app_secret):
    signature = request.headers.get("X-Hub-Signature-256", "")
    if not app_secret or not signature:
        return False
    expected = "sha256=" + hmac.new(app_secret.encode("utf-8"), request.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def claim_webhook_event(tenant, channel, event_id, payload):
    """Return (event, created); unique DB constraint makes concurrent retries safe."""
    if not event_id:
        return None, True
    digest = hashlib.sha256(payload or b"").hexdigest()
    try:
        event, created = WebhookEvent.objects.get_or_create(
            tenant=tenant, channel=channel, external_event_id=str(event_id)[:255],
            defaults={"payload_hash": digest, "status": WebhookEvent.STATUS_RECEIVED},
        )
        # Never re-run a provider event once claimed: it may already have created an
        # order/booking before the outbound reply failed. This prevents duplicate actions.
        return event, created
    except IntegrityError:
        return WebhookEvent.objects.filter(tenant=tenant, channel=channel, external_event_id=str(event_id)[:255]).first(), False


def process_whatsapp_payload(request, tenant, app_secret):
    if not tenant or not tenant.is_active or not tenant.whatsapp_enabled or not tenant.whatsapp_access_token_enc:
        return JsonResponse({"status": "ignored"})
    if not verify_meta_signature(request, app_secret):
        return JsonResponse({"status": "invalid_signature"}, status=403)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
        value = body["entry"][0]["changes"][0]["value"]
        messages = value.get("messages")
        if not messages:
            return JsonResponse({"status": "no_message"})
        msg = messages[0]
        if msg.get("type") != "text":
            return JsonResponse({"status": "non_text"})
        from_number = msg["from"]
        text_body = msg["text"]["body"]
        event, created = claim_webhook_event(tenant, "whatsapp", msg.get("id"), request.body)
        if not created:
            return JsonResponse({"status": "duplicate"})
        contacts = value.get("contacts", [])
        profile_name = contacts[0].get("profile", {}).get("name", from_number) if contacts else from_number
        bot_res = handle_incoming_message(
            tenant_id=tenant.id, channel="whatsapp", external_user_id=from_number,
            user_message=text_body, user_name=profile_name
        )
        wa_token = decrypt_secret(tenant.whatsapp_access_token_enc)
        with httpx.Client(timeout=15.0) as client:
            response = client.post(
                f"https://graph.facebook.com/v20.0/{tenant.whatsapp_phone_number_id}/messages",
                headers={"Authorization": f"Bearer {wa_token}", "Content-Type": "application/json"},
                json={"messaging_product": "whatsapp", "to": from_number, "type": "text", "text": {"body": bot_res["reply"]}},
            )
            response.raise_for_status()
        if event:
            event.status = WebhookEvent.STATUS_PROCESSED
            event.processed_at = timezone.now()
            event.save(update_fields=["status", "processed_at"])
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
        if "event" in locals() and event:
            event.status = WebhookEvent.STATUS_FAILED
            event.error_message = "Invalid WhatsApp payload"
            event.save(update_fields=["status", "error_message"])
        return JsonResponse({"status": "invalid_payload"}, status=400)
    except Exception:
        if "event" in locals() and event:
            event.status = WebhookEvent.STATUS_FAILED
            event.error_message = "WhatsApp message processing failed"
            event.save(update_fields=["status", "error_message"])
        return JsonResponse({"status": "processing_error"}, status=500)
    return JsonResponse({"status": "ok"})


def serialize_tenant(t: Tenant) -> dict:
    gemini_plain = decrypt_secret(t.gemini_api_key_enc)
    tg_plain = decrypt_secret(t.telegram_bot_token_enc)
    wa_plain = decrypt_secret(t.whatsapp_access_token_enc)
    if t.whatsapp_app_mode == "platform":
        platform_config = PlatformWhatsAppSettings.current()
        wa_app_id = platform_config.app_id
        wa_app_secret_configured = bool(decrypt_secret(platform_config.app_secret_enc) or getattr(settings, "META_APP_SECRET", ""))
        wa_verify_configured = bool(decrypt_secret(platform_config.verify_token_enc))
    elif t.whatsapp_app_mode == "own_shared":
        wa_app_id = t.organization.whatsapp_shared_app_id
        wa_app_secret_configured = bool(decrypt_secret(t.organization.whatsapp_shared_app_secret_enc))
        wa_verify_configured = bool(decrypt_secret(t.organization.whatsapp_shared_verify_token_enc))
    else:
        wa_app_id = t.whatsapp_app_id
        wa_app_secret_configured = bool(decrypt_secret(t.whatsapp_app_secret_enc))
        wa_verify_configured = bool(decrypt_secret(t.whatsapp_verify_token) or t.whatsapp_verify_token)
    return {
        "id": str(t.id),
        "organization_id": str(t.organization_id),
        "name": t.name,
        "business_type": t.business_type,
        "language": t.language,
        "is_active": t.is_active,
        "system_prompt": t.system_prompt,
        "active_workflows": t.active_workflows or [],
        "workflow_config": t.workflow_config or {},
        "gemini_configured": bool(gemini_plain),
        "gemini_key_masked": mask_secret(gemini_plain),
        "gemini_model": t.gemini_model,
        "telegram_configured": bool(tg_plain),
        "telegram_token_masked": mask_secret(tg_plain),
        "telegram_enabled": t.telegram_enabled,
        "whatsapp_configured": bool(wa_plain),
        "whatsapp_token_masked": mask_secret(wa_plain),
        "whatsapp_phone_number_id": t.whatsapp_phone_number_id,
        "whatsapp_verify_token_configured": wa_verify_configured,
        "whatsapp_enabled": t.whatsapp_enabled,
        "whatsapp_app_mode": t.whatsapp_app_mode,
        "whatsapp_app_id": wa_app_id,
        "whatsapp_app_secret_configured": wa_app_secret_configured,
        "whatsapp_webhook_url": whatsapp_webhook_url(t),
        "platform_whatsapp_allowed": platform_whatsapp_allowed(t.organization),
        "platform_whatsapp_bot_limit": platform_whatsapp_limit(t.organization),
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def enqueue_knowledge_source(source, raw_text=None):
    """Queue source ingestion and mark it failed immediately if Redis is unavailable."""
    try:
        process_knowledge_source_task.delay(str(source.id), raw_text)
        return True
    except Exception:
        source.status = "failed"
        source.error_message = "تعذر إرسال المصدر إلى خدمة المعالجة الخلفية. تحقق من تشغيل Redis وCelery ثم أعد المحاولة."
        source.save(update_fields=["status", "error_message"])
        return False


def serialize_source(s: KnowledgeSource) -> dict:
    return {
        "id": str(s.id),
        "source_type": s.source_type,
        "title": s.title,
        "status": s.status,
        "error_message": s.error_message,
        "chunks_count": s.chunks_count,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def accessible_tenant(request, tenant_id, require_manage=False):
    """Return a tenant only when the authenticated user belongs to its organization."""
    qs = Tenant.objects.select_related("organization").filter(id=tenant_id)
    if request.user.is_superuser:
        return qs.first()

    tenant = qs.filter(
        organization__memberships__user=request.user
    ).distinct().first()
    if not tenant:
        return None

    if require_manage:
        allowed = Membership.objects.filter(
            organization_id=tenant.organization_id,
            user=request.user,
            role__in=[Membership.ROLE_OWNER, Membership.ROLE_ADMIN],
        ).exists()
        if not allowed:
            return False
    return tenant


def get_user_organization(request, organization_id=None, require_manage=True):
    memberships = Membership.objects.select_related("organization").filter(user=request.user)
    if organization_id:
        try:
            organization_id = uuid.UUID(str(organization_id))
        except (TypeError, ValueError, AttributeError):
            return None
        memberships = memberships.filter(organization_id=organization_id)
    if require_manage:
        memberships = memberships.filter(role__in=[Membership.ROLE_OWNER, Membership.ROLE_ADMIN])
    return memberships.first()


def get_platform_organization():
    organization, _ = Organization.objects.get_or_create(
        name="مساحة إدارة المنصة"
    )
    return organization


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([RegisterRateThrottle])
def register_view(request):
    """Public self-service signup. Creates an isolated organization and its owner."""
    email = (request.data.get("email") or "").strip().lower()
    password = request.data.get("password") or ""
    organization_name = (request.data.get("organization_name") or "").strip()

    if not email or "@" not in email or len(email) > 150:
        return Response({"detail": "يرجى إدخال بريد إلكتروني صحيح"}, status=status.HTTP_400_BAD_REQUEST)
    if not organization_name:
        return Response({"detail": "اسم المؤسسة أو النشاط مطلوب"}, status=status.HTTP_400_BAD_REQUEST)

    User = get_user_model()
    if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
        return Response({"detail": "هذا البريد الإلكتروني مسجل بالفعل"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        validate_password(password)
    except ValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        user = User.objects.create_user(username=email, email=email, password=password)
        organization = Organization.objects.create(name=organization_name)
        Membership.objects.create(
            organization=organization, user=user, role=Membership.ROLE_OWNER
        )
        token = Token.objects.create(user=user)

    return Response(
        {"access_token": token.key, "token_type": "Token", "user": serialize_user(user)},
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginRateThrottle])
def login_view(request):
    identifier = (request.data.get("email") or request.data.get("username") or "").strip()
    password = request.data.get("password") or ""

    User = get_user_model()
    username = identifier
    if "@" in identifier:
        user_obj = User.objects.filter(email__iexact=identifier).first()
        if user_obj:
            username = user_obj.username

    user = authenticate(request, username=username, password=password)
    if not user or not user.is_active:
        return Response({"detail": "البريد الإلكتروني أو كلمة المرور غير صحيحة"}, status=status.HTTP_401_UNAUTHORIZED)
    # Rotate the API token at each successful login; this also renews its lifetime.
    Token.objects.filter(user=user).delete()
    token = Token.objects.create(user=user)
    return Response({
        "access_token": token.key,
        "token_type": "Token",
        "user": serialize_user(user),
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def current_user_view(request):
    return Response(serialize_user(request.user))


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def create_customer_account(request):
    """Platform-admin workflow for listing and creating isolated customer accounts."""
    if not request.user.is_superuser:
        return Response({"detail": "هذه العملية متاحة لمالك المنصة فقط"}, status=status.HTTP_403_FORBIDDEN)

    if request.method == "GET":
        organizations = Organization.objects.prefetch_related("memberships__user", "tenants").all()
        return Response([
            {
                "id": str(org.id),
                "name": org.name,
                "created_at": org.created_at.isoformat() if org.created_at else None,
                "tenant_count": org.tenants.count(),
                "max_bots": org.max_bots,
                "platform_whatsapp_exempt": org.platform_whatsapp_exempt,
                "platform_whatsapp_bot_limit": org.platform_whatsapp_bot_limit,
                "platform_whatsapp_allowed": platform_whatsapp_allowed(org),
                "members": [
                    {
                        "email": membership.user.email,
                        "role": membership.role,
                        "is_active": membership.user.is_active,
                    }
                    for membership in org.memberships.all()
                ],
            }
            for org in organizations
        ])

    email = (request.data.get("email") or "").strip().lower()
    password = request.data.get("password") or ""
    organization_name = (request.data.get("organization_name") or "").strip()
    tenant_name = (request.data.get("tenant_name") or "").strip()

    if not email or "@" not in email or len(email) > 150 or not organization_name:
        return Response({"detail": "البريد الإلكتروني واسم المؤسسة مطلوبان"}, status=status.HTTP_400_BAD_REQUEST)

    User = get_user_model()
    if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
        return Response({"detail": "هذا البريد الإلكتروني مسجل بالفعل"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        validate_password(password)
    except ValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        user = User.objects.create_user(username=email, email=email, password=password)
        organization = Organization.objects.create(name=organization_name)
        Membership.objects.create(organization=organization, user=user, role=Membership.ROLE_OWNER)
        tenant = None
        if tenant_name:
            tenant = Tenant.objects.create(
                organization=organization,
                name=tenant_name,
                business_type=request.data.get("business_type", "general"),
                language=request.data.get("language", "ar"),
                active_workflows=[],
                workflow_config={},
            )

    return Response({
        "user": serialize_user(user),
        "organization": {"id": str(organization.id), "name": organization.name},
        "tenant": serialize_tenant(tenant) if tenant else None,
    }, status=status.HTTP_201_CREATED)


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def admin_update_organization(request, organization_id):
    if not request.user.is_superuser:
        return Response({"detail": "هذه العملية متاحة لمالك المنصة فقط"}, status=status.HTTP_403_FORBIDDEN)
    organization = Organization.objects.filter(id=organization_id).first()
    if not organization:
        return Response({"detail": "المؤسسة غير موجودة"}, status=status.HTTP_404_NOT_FOUND)
    update_fields = []
    if "max_bots" in request.data:
        try:
            max_bots = int(request.data.get("max_bots"))
            if max_bots < 1 or max_bots > 1000:
                raise ValueError
        except (TypeError, ValueError):
            return Response({"detail": "حد البوتات يجب أن يكون رقماً صحيحاً بين 1 و1000"}, status=status.HTTP_400_BAD_REQUEST)
        organization.max_bots = max_bots
        update_fields.append("max_bots")
    if "platform_whatsapp_exempt" in request.data:
        organization.platform_whatsapp_exempt = bool(request.data.get("platform_whatsapp_exempt"))
        update_fields.append("platform_whatsapp_exempt")
    if "platform_whatsapp_bot_limit" in request.data:
        try:
            limit = int(request.data.get("platform_whatsapp_bot_limit"))
            if limit < 0 or limit > 1000:
                raise ValueError
        except (TypeError, ValueError):
            return Response({"detail": "حد استخدام تطبيق المنصة يجب أن يكون بين 0 و1000، والصفر يعني بلا حد"}, status=status.HTTP_400_BAD_REQUEST)
        organization.platform_whatsapp_bot_limit = limit
        update_fields.append("platform_whatsapp_bot_limit")
    if update_fields:
        organization.save(update_fields=update_fields + ["updated_at"])
    return Response({
        "id": str(organization.id), "max_bots": organization.max_bots,
        "tenant_count": organization.tenants.count(),
        "platform_whatsapp_exempt": organization.platform_whatsapp_exempt,
        "platform_whatsapp_bot_limit": organization.platform_whatsapp_bot_limit,
        "platform_whatsapp_allowed": platform_whatsapp_allowed(organization),
    })


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def tenants_collection(request):
    if request.method == "GET":
        if request.user.is_superuser:
            tenants = Tenant.objects.all()
        else:
            tenants = Tenant.objects.filter(
                organization__memberships__user=request.user
            ).distinct()
        return Response([serialize_tenant(t) for t in tenants])

    name = (request.data.get("name") or "").strip()
    if not name:
        return Response({"detail": "اسم العميل مطلوب"}, status=status.HTTP_400_BAD_REQUEST)

    if request.user.is_superuser:
        organization_id = request.data.get("organization_id")
        if organization_id:
            try:
                organization_id = uuid.UUID(str(organization_id))
            except (TypeError, ValueError, AttributeError):
                return Response({"detail": "معرّف المؤسسة غير صحيح"}, status=status.HTTP_400_BAD_REQUEST)
            organization = Organization.objects.filter(id=organization_id).first()
            if not organization:
                return Response({"detail": "المؤسسة غير موجودة"}, status=status.HTTP_404_NOT_FOUND)
        else:
            organization = get_platform_organization()
    else:
        membership = get_user_organization(request, request.data.get("organization_id"))
        if not membership:
            return Response({"detail": "لا تملك صلاحية إنشاء مساحة في هذه المؤسسة"}, status=status.HTTP_403_FORBIDDEN)
        organization = membership.organization

    with transaction.atomic():
        organization = Organization.objects.select_for_update().get(id=organization.id)
        current_count = Tenant.objects.filter(organization=organization).count()
        if not request.user.is_superuser and current_count >= organization.max_bots:
            return Response({
                "detail": "ليس لديك صلاحية إنشاء بوت آخر؛ لقد وصلت إلى الحد المسموح به لحسابك.",
                "code": "bot_limit_reached",
                "bot_limit": organization.max_bots,
                "bot_count": current_count,
            }, status=status.HTTP_403_FORBIDDEN)
        tenant = Tenant.objects.create(
            organization=organization,
            name=name,
            business_type=request.data.get("business_type", "general"),
            language=request.data.get("language", "ar"),
            active_workflows=[],
            workflow_config={},
        )
    return Response(serialize_tenant(tenant), status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def tenant_detail(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id, require_manage=request.method in ("PATCH", "DELETE"))
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية تعديل مساحة العميل"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)

    if request.method == "GET":
        return Response(serialize_tenant(tenant))

    if request.method == "PATCH":
        allowed_fields = ["name", "business_type", "language", "is_active", "system_prompt", "active_workflows", "workflow_config"]
        for field in allowed_fields:
            if field in request.data:
                setattr(tenant, field, request.data[field])
        tenant.save()
        return Response(serialize_tenant(tenant))

    tenant.delete()
    return Response({"deleted": True})


@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def tenant_secrets(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id, require_manage=True)
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية تعديل إعدادات العميل"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)

    data = request.data
    was_whatsapp_enabled = tenant.whatsapp_enabled
    previous_app_mode = tenant.whatsapp_app_mode
    requested_mode = data.get("whatsapp_app_mode")
    if requested_mode:
        if requested_mode not in ("platform", "own_per_bot", "own_shared"):
            return Response({"detail": "طريقة ربط تطبيق WhatsApp غير صحيحة"}, status=status.HTTP_400_BAD_REQUEST)
        if requested_mode == "platform":
            enabling_platform = bool(data.get("whatsapp_enabled", was_whatsapp_enabled)) and not was_whatsapp_enabled
            if not platform_whatsapp_allowed(tenant.organization) and (tenant.whatsapp_app_mode != "platform" or enabling_platform):
                return Response({"detail": "لم يمنحك مالك المنصة صلاحية استخدام تطبيق Meta الخاص بالمنصة"}, status=status.HTTP_403_FORBIDDEN)
        if requested_mode == "own_per_bot" and data.get("whatsapp_app_secret"):
            tenant.whatsapp_app_secret_enc = encrypt_secret(str(data["whatsapp_app_secret"]).strip())
        tenant.whatsapp_app_mode = requested_mode
    if "whatsapp_app_id" in data:
        tenant.whatsapp_app_id = str(data.get("whatsapp_app_id") or "").strip() or None
    if data.get("whatsapp_app_secret") and tenant.whatsapp_app_mode == "own_per_bot":
        tenant.whatsapp_app_secret_enc = encrypt_secret(str(data["whatsapp_app_secret"]).strip())
    if data.get("gemini_api_key"):
        tenant.gemini_api_key_enc = encrypt_secret(str(data["gemini_api_key"]).strip())
    if "gemini_model" in data and data["gemini_model"]:
        tenant.gemini_model = data["gemini_model"]
    if data.get("telegram_bot_token"):
        tenant.telegram_bot_token_enc = encrypt_secret(str(data["telegram_bot_token"]).strip())
    if "telegram_enabled" in data:
        tenant.telegram_enabled = bool(data["telegram_enabled"])
    if data.get("whatsapp_access_token"):
        tenant.whatsapp_access_token_enc = encrypt_secret(str(data["whatsapp_access_token"]).strip())
    if "whatsapp_phone_number_id" in data:
        tenant.whatsapp_phone_number_id = data["whatsapp_phone_number_id"]
    if "whatsapp_verify_token" in data:
        verify_token = str(data["whatsapp_verify_token"] or "").strip()
        tenant.whatsapp_verify_token = encrypt_secret(verify_token) if verify_token else None
    if "whatsapp_enabled" in data:
        tenant.whatsapp_enabled = bool(data["whatsapp_enabled"])
    if tenant.whatsapp_enabled:
        with transaction.atomic():
            # Serialize enablement requests per organization so concurrent requests
            # cannot exceed the shared-app bot limit.
            Organization.objects.select_for_update().get(id=tenant.organization_id)
            if not tenant.whatsapp_access_token_enc or not tenant.whatsapp_phone_number_id:
                return Response({"detail": "أدخل WhatsApp Access Token وPhone Number ID قبل تفعيل القناة"}, status=status.HTTP_400_BAD_REQUEST)
            if tenant.whatsapp_app_mode == "platform":
                if not platform_whatsapp_allowed(tenant.organization) and not (previous_app_mode == "platform" and was_whatsapp_enabled):
                    return Response({"detail": "لم يمنحك مالك المنصة صلاحية استخدام تطبيق Meta الخاص بالمنصة"}, status=status.HTTP_403_FORBIDDEN)
                platform_config = PlatformWhatsAppSettings.current()
                if not (decrypt_secret(platform_config.app_secret_enc) or getattr(settings, "META_APP_SECRET", "")) or not decrypt_secret(platform_config.verify_token_enc):
                    return Response({"detail": "لم يكتمل إعداد Meta App Secret وWebhook Verify Token لتطبيق المنصة"}, status=status.HTTP_400_BAD_REQUEST)
                limit = platform_whatsapp_limit(tenant.organization)
                already_counted = Tenant.objects.filter(organization=tenant.organization, whatsapp_app_mode="platform", whatsapp_enabled=True).exclude(id=tenant.id).count()
                if limit and already_counted >= limit:
                    return Response({"detail": f"وصلت إلى الحد المسموح لاستخدام تطبيق المنصة ({limit} بوت)."}, status=status.HTTP_403_FORBIDDEN)
            elif tenant.whatsapp_app_mode == "own_per_bot":
                if not decrypt_secret(tenant.whatsapp_app_secret_enc):
                    return Response({"detail": "أدخل Meta App Secret الخاص بهذا البوت قبل تفعيل WhatsApp"}, status=status.HTTP_400_BAD_REQUEST)
                if not (decrypt_secret(tenant.whatsapp_verify_token) or tenant.whatsapp_verify_token):
                    return Response({"detail": "أدخل Webhook Verify Token الخاص بهذا البوت قبل تفعيل WhatsApp"}, status=status.HTTP_400_BAD_REQUEST)
            elif tenant.whatsapp_app_mode == "own_shared":
                if not decrypt_secret(tenant.organization.whatsapp_shared_app_secret_enc):
                    return Response({"detail": "أدخل Meta App Secret المشترك للمؤسسة أولاً"}, status=status.HTTP_400_BAD_REQUEST)
                if not decrypt_secret(tenant.organization.whatsapp_shared_verify_token_enc):
                    return Response({"detail": "أدخل Webhook Verify Token المشترك للمؤسسة أولاً"}, status=status.HTTP_400_BAD_REQUEST)
            tenant.save()
    else:
        tenant.save()
    return Response(serialize_tenant(tenant))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def register_telegram_webhook(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id, require_manage=True)
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية إدارة هذا العميل"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant or not tenant.telegram_bot_token_enc:
        return Response({"detail": "يجب حفظ رمز بوت تلجرام (Bot Token) أولا"}, status=status.HTTP_400_BAD_REQUEST)

    bot_token = decrypt_secret(tenant.telegram_bot_token_enc)
    if not bot_token:
        return Response({"detail": "تعذر قراءة رمز بوت تلجرام المحفوظ؛ تحقق من مفتاح التشفير."}, status=status.HTTP_400_BAD_REQUEST)
    webhook_url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/api/v1/webhooks/telegram/{tenant.id}"
    previous_secret = tenant.telegram_webhook_secret
    new_secret = secrets.token_urlsafe(32)
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"https://api.telegram.org/bot{bot_token}/setWebhook",
                json={"url": webhook_url, "secret_token": new_secret},
            )
            tg_data = resp.json()
            if not tg_data.get("ok"):
                return Response({"detail": f"فشل الربط مع تلجرام: {tg_data.get('description', 'خطأ غير معروف')}"}, status=status.HTTP_400_BAD_REQUEST)
    except (httpx.HTTPError, ValueError):
        return Response({"detail": "تعذر الاتصال بخدمة تلجرام لإعداد Webhook."}, status=status.HTTP_502_BAD_GATEWAY)
    tenant.telegram_webhook_secret = new_secret
    tenant.save(update_fields=["telegram_webhook_secret", "updated_at"])
    return Response({"status": "connected", "webhook_url": webhook_url})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def test_tenant_chat(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    message = (request.data.get("message") or "").strip()
    if not message:
        return Response({"detail": "الرسالة مطلوبة"}, status=status.HTTP_400_BAD_REQUEST)
    session_id = request.data.get("session_id") or "admin_test_session"
    res = handle_incoming_message(
        tenant_id=tenant.id, channel="web_test", external_user_id=session_id,
        user_message=message, user_name=request.user.email or request.user.username
    )
    return Response(res)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def tenant_ai_usage(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id)
    if not tenant:
        return Response({"detail": "البوت غير موجود"}, status=status.HTTP_404_NOT_FOUND)

    from django.db.models import Sum, Count
    totals = AIUsage.objects.filter(tenant=tenant).aggregate(
        requests=Count("id"),
        prompt_tokens=Sum("prompt_tokens"),
        completion_tokens=Sum("completion_tokens"),
        total_tokens=Sum("total_tokens"),
    )
    rows = AIUsage.objects.filter(tenant=tenant).values("model").annotate(
        requests=Count("id"),
        total_tokens=Sum("total_tokens"),
    ).order_by("-total_tokens")
    return Response({
        "requests": totals["requests"] or 0,
        "prompt_tokens": totals["prompt_tokens"] or 0,
        "completion_tokens": totals["completion_tokens"] or 0,
        "total_tokens": totals["total_tokens"] or 0,
        "by_model": list(rows),
        "cost": None,
        "cost_note": "لا يتم تقدير التكلفة مالياً لأن الأسعار تختلف حسب النموذج والمنطقة وتتغير بمرور الوقت.",
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_tenant_conversations(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    convs = Conversation.objects.filter(tenant=tenant)
    return Response([{
        "id": str(c.id), "channel": c.channel, "external_user_id": c.external_user_id,
        "user_name": c.user_name, "messages": c.messages,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    } for c in convs])


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_tenant_actions(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    actions = BotActionRecord.objects.filter(tenant=tenant)
    return Response([{
        "id": str(a.id), "action_type": a.action_type, "customer_name": a.customer_name,
        "customer_contact": a.customer_contact, "details": a.details, "status": a.status,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "updated_at": a.updated_at.isoformat() if a.updated_at else None,
        "resolution_note": a.resolution_note,
    } for a in actions])


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def update_tenant_action(request, tenant_id, action_id):
    """Allow authorized tenant managers to move a sales/booking action through its lifecycle."""
    tenant = accessible_tenant(request, tenant_id, require_manage=True)
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية إدارة الطلبات والإجراءات"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant:
        return Response({"detail": "البوت غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    action = BotActionRecord.objects.filter(id=action_id, tenant=tenant).first()
    if not action:
        return Response({"detail": "الإجراء غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    allowed = {"pending", "confirmed", "rejected", "completed", "cancelled"}
    new_status = str(request.data.get("status") or "").strip().lower()
    if new_status not in allowed:
        return Response({"detail": "الحالة غير صحيحة", "allowed_statuses": sorted(allowed)}, status=status.HTTP_400_BAD_REQUEST)
    if action.status in {"completed", "cancelled", "rejected"} and new_status != action.status:
        return Response({"detail": "لا يمكن تغيير إجراء مغلق؛ أنشئ إجراءً جديداً عند الحاجة"}, status=status.HTTP_409_CONFLICT)
    action.status = new_status
    action.resolution_note = str(request.data.get("resolution_note") or "")[:2000]
    action.save(update_fields=["status", "resolution_note", "updated_at"])
    return Response({"id": str(action.id), "status": action.status, "resolution_note": action.resolution_note, "updated_at": action.updated_at.isoformat()})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def knowledge_list(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    sources = KnowledgeSource.objects.filter(tenant=tenant)
    return Response([serialize_source(s) for s in sources])


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def knowledge_upload_pdf(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id, require_manage=True)
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية إدارة قاعدة المعرفة"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    file = request.FILES.get("file")
    if not file or not file.name.lower().endswith(".pdf"):
        return Response({"detail": "يسمح برفع ملفات PDF فقط"}, status=status.HTTP_400_BAD_REQUEST)
    if file.size > settings.MAX_KNOWLEDGE_UPLOAD_BYTES:
        return Response({"detail": "حجم الملف يتجاوز الحد المسموح (10 ميجابايت افتراضياً)"}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
    if file.read(5) != b"%PDF-":
        return Response({"detail": "محتوى الملف ليس ملف PDF صالحاً"}, status=status.HTTP_400_BAD_REQUEST)
    file.seek(0)
    tenant_dir = os.path.join(settings.UPLOAD_DIR, str(tenant.id))
    os.makedirs(tenant_dir, exist_ok=True)
    safe_name = os.path.basename(file.name).replace("\\", "_").replace("/", "_")
    file_path = os.path.join(tenant_dir, f"{uuid.uuid4()}_{safe_name}")
    written = 0
    with open(file_path, "wb") as output:
        for chunk in file.chunks():
            written += len(chunk)
            if written > settings.MAX_KNOWLEDGE_UPLOAD_BYTES:
                output.close()
                os.remove(file_path)
                return Response({"detail": "حجم الملف يتجاوز الحد المسموح"}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
            output.write(chunk)
    source = KnowledgeSource.objects.create(
        tenant=tenant, source_type="pdf", title=safe_name, source_uri=file_path, status="processing"
    )
    if not enqueue_knowledge_source(source):
        return Response(serialize_source(source), status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response(serialize_source(source), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def knowledge_add_url(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id, require_manage=True)
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية إدارة قاعدة المعرفة"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    url = (request.data.get("url") or "").strip()
    try:
        url = validate_public_http_url(url)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    source = KnowledgeSource.objects.create(
        tenant=tenant, source_type="url",
        title=request.data.get("title") or url, source_uri=url, status="processing"
    )
    if not enqueue_knowledge_source(source):
        return Response(serialize_source(source), status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response(serialize_source(source), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def knowledge_add_text(request, tenant_id):
    tenant = accessible_tenant(request, tenant_id, require_manage=True)
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية إدارة قاعدة المعرفة"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    raw_text = (request.data.get("content") or "").strip()
    if not raw_text:
        return Response({"detail": "النص المرجعي مطلوب"}, status=status.HTTP_400_BAD_REQUEST)
    source = KnowledgeSource.objects.create(
        tenant=tenant, source_type="text",
        title=request.data.get("title") or "نص مرجعي", status="processing"
    )
    if not enqueue_knowledge_source(source, raw_text):
        return Response(serialize_source(source), status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response(serialize_source(source), status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def knowledge_delete(request, tenant_id, source_id):
    tenant = accessible_tenant(request, tenant_id, require_manage=True)
    if tenant is False:
        return Response({"detail": "ليست لديك صلاحية إدارة قاعدة المعرفة"}, status=status.HTTP_403_FORBIDDEN)
    if not tenant:
        return Response({"detail": "العميل غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    source = KnowledgeSource.objects.filter(id=source_id, tenant=tenant).first()
    if not source:
        return Response({"detail": "المصدر غير موجود"}, status=status.HTTP_404_NOT_FOUND)
    if source.source_type == "pdf" and source.source_uri and os.path.exists(source.source_uri):
        os.remove(source.source_uri)
    source.delete()
    return Response({"deleted": True})


@csrf_exempt
def telegram_webhook(request, tenant_id):
    if request.method != "POST":
        return JsonResponse({"ok": True})
    tenant = Tenant.objects.filter(id=tenant_id, is_active=True).first()
    if not tenant or not tenant.telegram_enabled or not tenant.telegram_bot_token_enc:
        return JsonResponse({"ok": True})
    supplied_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not tenant.telegram_webhook_secret or not hmac.compare_digest(supplied_secret, tenant.telegram_webhook_secret):
        return JsonResponse({"ok": False}, status=403)
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"ok": False}, status=400)
    message = payload.get("message")
    if not message or "text" not in message:
        return JsonResponse({"ok": True})
    event, created = claim_webhook_event(tenant, "telegram", payload.get("update_id"), request.body)
    if not created:
        return JsonResponse({"ok": True, "duplicate": True})
    chat = message.get("chat") or {}
    if not chat.get("id"):
        return JsonResponse({"ok": True})
    chat_id = str(chat["id"])
    bot_res = handle_incoming_message(
        tenant_id=tenant.id, channel="telegram", external_user_id=chat_id,
        user_message=message["text"], user_name=(message.get("from") or {}).get("first_name", "")
    )
    bot_token = decrypt_secret(tenant.telegram_bot_token_enc)
    try:
        with httpx.Client(timeout=15.0) as client:
            response = client.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={"chat_id": chat_id, "text": bot_res["reply"]}
            )
            response.raise_for_status()
        if event:
            event.status = WebhookEvent.STATUS_PROCESSED
            event.processed_at = timezone.now()
            event.save(update_fields=["status", "processed_at"])
    except Exception:
        if event:
            event.status = WebhookEvent.STATUS_FAILED
            event.error_message = "Telegram message processing failed"
            event.save(update_fields=["status", "error_message"])
        return JsonResponse({"ok": False}, status=500)
    return JsonResponse({"ok": True})


@csrf_exempt
def whatsapp_webhook(request, tenant_id):
    tenant = Tenant.objects.select_related("organization").filter(id=tenant_id).first()
    if not tenant:
        return HttpResponse("Forbidden", status=403) if request.method == "GET" else JsonResponse({"status": "ignored"})
    if request.method == "GET":
        if tenant.whatsapp_app_mode == "platform":
            verify = decrypt_secret(PlatformWhatsAppSettings.current().verify_token_enc) or decrypt_secret(tenant.whatsapp_verify_token) or tenant.whatsapp_verify_token
        elif tenant.whatsapp_app_mode == "own_shared":
            verify = decrypt_secret(tenant.organization.whatsapp_shared_verify_token_enc)
        else:
            verify = decrypt_secret(tenant.whatsapp_verify_token) or tenant.whatsapp_verify_token
        if request.GET.get("hub.mode") == "subscribe" and verify and hmac.compare_digest(request.GET.get("hub.verify_token", ""), verify):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponse("Forbidden", status=403)
    if request.method != "POST":
        return JsonResponse({"status": "method_not_allowed"}, status=405)
    if tenant.whatsapp_app_mode == "platform":
        config = PlatformWhatsAppSettings.current()
        if not platform_tenant_allowed(tenant):
            return JsonResponse({"status": "platform_app_disabled_or_limit_reached"})
        return process_whatsapp_payload(request, tenant, decrypt_secret(config.app_secret_enc) or getattr(settings, "META_APP_SECRET", ""))
    if tenant.whatsapp_app_mode == "own_shared":
        secret = decrypt_secret(tenant.organization.whatsapp_shared_app_secret_enc)
    else:
        secret = decrypt_secret(tenant.whatsapp_app_secret_enc)
    return process_whatsapp_payload(request, tenant, secret)


@csrf_exempt
def platform_whatsapp_webhook(request):
    config = PlatformWhatsAppSettings.current()
    if request.method == "GET":
        verify = decrypt_secret(config.verify_token_enc)
        if request.GET.get("hub.mode") == "subscribe" and verify and hmac.compare_digest(request.GET.get("hub.verify_token", ""), verify):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponse("Forbidden", status=403)
    if request.method != "POST":
        return JsonResponse({"status": "method_not_allowed"}, status=405)
    app_secret = decrypt_secret(config.app_secret_enc) or getattr(settings, "META_APP_SECRET", "")
    if not verify_meta_signature(request, app_secret):
        return JsonResponse({"status": "invalid_signature"}, status=403)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
        value = body["entry"][0]["changes"][0]["value"]
        phone_id = str(value["metadata"]["phone_number_id"])
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"status": "invalid_payload"}, status=400)
    tenant = Tenant.objects.select_related("organization").filter(
        whatsapp_app_mode="platform", whatsapp_phone_number_id=phone_id, whatsapp_enabled=True, is_active=True
    ).first()
    if not tenant or not platform_tenant_allowed(tenant):
        return JsonResponse({"status": "platform_app_disabled"})
    return process_whatsapp_payload(request, tenant, app_secret)


@csrf_exempt
def organization_whatsapp_webhook(request, organization_id):
    organization = Organization.objects.filter(id=organization_id).first()
    if not organization:
        return HttpResponse("Forbidden", status=403) if request.method == "GET" else JsonResponse({"status": "ignored"})
    verify = decrypt_secret(organization.whatsapp_shared_verify_token_enc)
    if request.method == "GET":
        if request.GET.get("hub.mode") == "subscribe" and verify and hmac.compare_digest(request.GET.get("hub.verify_token", ""), verify):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponse("Forbidden", status=403)
    if request.method != "POST":
        return JsonResponse({"status": "method_not_allowed"}, status=405)
    app_secret = decrypt_secret(organization.whatsapp_shared_app_secret_enc)
    if not verify_meta_signature(request, app_secret):
        return JsonResponse({"status": "invalid_signature"}, status=403)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
        value = body["entry"][0]["changes"][0]["value"]
        phone_id = str(value["metadata"]["phone_number_id"])
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"status": "invalid_payload"}, status=400)
    tenant = Tenant.objects.filter(
        organization=organization, whatsapp_app_mode="own_shared", whatsapp_phone_number_id=phone_id,
        whatsapp_enabled=True, is_active=True
    ).first()
    return process_whatsapp_payload(request, tenant, app_secret)


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def platform_whatsapp_settings(request):
    if not request.user.is_superuser:
        return Response({"detail": "هذه الإعدادات متاحة لمالك المنصة فقط"}, status=status.HTTP_403_FORBIDDEN)
    config = PlatformWhatsAppSettings.current()
    if request.method == "GET":
        return Response({
            "access_mode": config.access_mode,
            "app_id": config.app_id,
            "app_secret_configured": bool(decrypt_secret(config.app_secret_enc) or getattr(settings, "META_APP_SECRET", "")),
            "verify_token_configured": bool(decrypt_secret(config.verify_token_enc)),
            "runner_state": "running" if config.access_mode != PlatformWhatsAppSettings.MODE_DENY_STOP else "stopped_for_non_exempt",
        })
    mode = request.data.get("access_mode")
    if mode not in dict(PlatformWhatsAppSettings.MODE_CHOICES):
        return Response({"detail": "وضع صلاحية تطبيق المنصة غير صحيح"}, status=status.HTTP_400_BAD_REQUEST)
    config.access_mode = mode
    if "app_id" in request.data:
        config.app_id = str(request.data.get("app_id") or "").strip() or None
    if request.data.get("app_secret"):
        config.app_secret_enc = encrypt_secret(str(request.data["app_secret"]).strip())
    if request.data.get("verify_token"):
        config.verify_token_enc = encrypt_secret(str(request.data["verify_token"]).strip())
    if mode in (PlatformWhatsAppSettings.MODE_ALLOW_ONE, PlatformWhatsAppSettings.MODE_ALLOW_ALL):
        effective_secret = decrypt_secret(config.app_secret_enc) or getattr(settings, "META_APP_SECRET", "")
        effective_verify = decrypt_secret(config.verify_token_enc)
        if not effective_secret or not effective_verify:
            return Response({"detail": "أدخل Meta App Secret وWebhook Verify Token قبل السماح للعملاء باستخدام تطبيق المنصة"}, status=status.HTTP_400_BAD_REQUEST)
    config.save()
    return Response({"access_mode": config.access_mode, "app_id": config.app_id, "app_secret_configured": bool(decrypt_secret(config.app_secret_enc) or getattr(settings, "META_APP_SECRET", "")), "verify_token_configured": bool(decrypt_secret(config.verify_token_enc))})


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def organization_whatsapp_app(request):
    membership = get_user_organization(request, request.data.get("organization_id") if request.method == "PUT" else request.query_params.get("organization_id"), require_manage=True)
    if request.user.is_superuser:
        org_id = request.data.get("organization_id") if request.method == "PUT" else request.query_params.get("organization_id")
        organization = Organization.objects.filter(id=org_id).first() if org_id else None
    else:
        organization = membership.organization if membership else None
    if not organization:
        return Response({"detail": "لا تملك صلاحية إدارة إعدادات WhatsApp لهذه المؤسسة"}, status=status.HTTP_403_FORBIDDEN)
    if request.method == "GET":
        return Response({"app_id": organization.whatsapp_shared_app_id, "app_secret_configured": bool(decrypt_secret(organization.whatsapp_shared_app_secret_enc)), "verify_token_configured": bool(decrypt_secret(organization.whatsapp_shared_verify_token_enc))})
    next_app_secret = str(request.data.get("app_secret") or "").strip() or decrypt_secret(organization.whatsapp_shared_app_secret_enc)
    next_verify_token = str(request.data.get("verify_token") or "").strip() or decrypt_secret(organization.whatsapp_shared_verify_token_enc)
    if request.data.get("apply_to_all_bots") and (not next_app_secret or not next_verify_token):
        return Response({"detail": "لتحويل جميع البوتات إلى التطبيق المشترك، أدخل Meta App Secret وWebhook Verify Token أولاً"}, status=status.HTTP_400_BAD_REQUEST)
    if "app_id" in request.data:
        organization.whatsapp_shared_app_id = str(request.data.get("app_id") or "").strip() or None
    if request.data.get("app_secret"):
        organization.whatsapp_shared_app_secret_enc = encrypt_secret(next_app_secret)
    if request.data.get("verify_token"):
        organization.whatsapp_shared_verify_token_enc = encrypt_secret(next_verify_token)
    organization.save(update_fields=["whatsapp_shared_app_id", "whatsapp_shared_app_secret_enc", "whatsapp_shared_verify_token_enc", "updated_at"])
    if request.data.get("apply_to_all_bots"):
        Tenant.objects.filter(organization=organization).update(whatsapp_app_mode="own_shared")
    return Response({"app_id": organization.whatsapp_shared_app_id, "app_secret_configured": bool(decrypt_secret(organization.whatsapp_shared_app_secret_enc)), "verify_token_configured": bool(decrypt_secret(organization.whatsapp_shared_verify_token_enc))})

