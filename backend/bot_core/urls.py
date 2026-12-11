from django.urls import path
from bot_core import views

urlpatterns = [
    path("auth/login", views.login_view),
    path("auth/register", views.register_view),
    path("auth/me", views.current_user_view),
    path("admin/accounts", views.create_customer_account),
    path("admin/accounts/<uuid:organization_id>", views.admin_update_organization),
    path("admin/whatsapp-platform", views.platform_whatsapp_settings),
    path("organizations/whatsapp-app", views.organization_whatsapp_app),
    path("tenants/", views.tenants_collection),
    path("tenants/<uuid:tenant_id>", views.tenant_detail),
    path("tenants/<uuid:tenant_id>/secrets", views.tenant_secrets),
    path("tenants/<uuid:tenant_id>/telegram/register-webhook", views.register_telegram_webhook),
    path("tenants/<uuid:tenant_id>/test-chat", views.test_tenant_chat),
    path("tenants/<uuid:tenant_id>/conversations", views.list_tenant_conversations),
    path("tenants/<uuid:tenant_id>/ai-usage", views.tenant_ai_usage),
    path("tenants/<uuid:tenant_id>/actions", views.list_tenant_actions),
    path("tenants/<uuid:tenant_id>/knowledge/", views.knowledge_list),
    path("tenants/<uuid:tenant_id>/knowledge/upload-pdf", views.knowledge_upload_pdf),
    path("tenants/<uuid:tenant_id>/knowledge/add-url", views.knowledge_add_url),
    path("tenants/<uuid:tenant_id>/knowledge/add-text", views.knowledge_add_text),
    path("tenants/<uuid:tenant_id>/knowledge/<uuid:source_id>", views.knowledge_delete),
    path("webhooks/telegram/<uuid:tenant_id>", views.telegram_webhook),
    path("webhooks/whatsapp/platform", views.platform_whatsapp_webhook),
    path("webhooks/whatsapp/organization/<uuid:organization_id>", views.organization_whatsapp_webhook),
    path("webhooks/whatsapp/<uuid:tenant_id>", views.whatsapp_webhook),
]
