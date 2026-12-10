from datetime import datetime, timezone
from typing import Dict, Any, Optional
from google.genai import types
from bot_core.models import Tenant, Conversation, BotActionRecord
from bot_core.security import decrypt_secret
from bot_core.services.gemini_service import GeminiClientWrapper
from bot_core.services.knowledge_service import search_tenant_knowledge

def build_workflow_tools(active_workflows: list) -> list:
    declarations = []
    if "sales" in active_workflows:
        declarations.append(
            types.FunctionDeclaration(
                name="submit_sales_order",
                description="تسجيل طلب شراء جديد للعميل بعد جمع اسمه ورقم تواصله وتفاصيل المنتجات والكميات وتأكيده للطلب.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "customer_name": types.Schema(type="STRING", description="اسم المشتري الكامل"),
                        "customer_contact": types.Schema(type="STRING", description="رقم الهاتف أو وسيلة التواصل"),
                        "items_summary": types.Schema(type="STRING", description="تفاصيل المنتجات والكميات والأسعار"),
                        "delivery_address": types.Schema(type="STRING", description="عنوان التوصيل إن وجد"),
                    },
                    required=["customer_name", "customer_contact", "items_summary"],
                ),
            )
        )
    if "booking" in active_workflows:
        declarations.append(
            types.FunctionDeclaration(
                name="create_booking_appointment",
                description="تثبيت موعد حجز جديد بعد التحقق من الخدمة المطلوبة والتاريخ والوقت واسم العميل ورقم تواصله.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "customer_name": types.Schema(type="STRING", description="اسم صاحب الحجز"),
                        "customer_contact": types.Schema(type="STRING", description="رقم الهاتف للتأكيد"),
                        "service_name": types.Schema(type="STRING", description="اسم الخدمة المطلوبة"),
                        "preferred_datetime": types.Schema(type="STRING", description="التاريخ والوقت المطلوب للحجز"),
                    },
                    required=["customer_name", "customer_contact", "service_name", "preferred_datetime"],
                ),
            )
        )
    if "support" in active_workflows:
        declarations.append(
            types.FunctionDeclaration(
                name="escalate_to_human",
                description="تصعيد المحادثة وتحويلها لموظف بشري عندما يطلب العميل ذلك أو عند وجود مشكلة خارج صلاحيات البوت.",
                parameters=types.Schema(
                    type="OBJECT",
                    properties={
                        "customer_name": types.Schema(type="STRING", description="اسم العميل إن وجد"),
                        "customer_contact": types.Schema(type="STRING", description="وسيلة التواصل"),
                        "reason": types.Schema(type="STRING", description="سبب التحويل للموظف"),
                    },
                    required=["reason"],
                ),
            )
        )
    if not declarations:
        return []
    return [types.Tool(function_declarations=declarations)]

def handle_incoming_message(
    tenant_id,
    channel: str,
    external_user_id: str,
    user_message: str,
    user_name: Optional[str] = None
) -> Dict[str, Any]:
    tenant = Tenant.objects.filter(id=tenant_id).first()
    if not tenant or not tenant.is_active:
        return {"reply": "عذرا، هذا البوت غير مفعل حاليا.", "sources_used": [], "action_triggered": None}

    if not tenant.gemini_api_key_enc:
        return {"reply": "تنبيه إداري: لم يتم إعداد مفتاح Gemini API لهذا الحساب بعد.", "sources_used": [], "action_triggered": None}

    api_key = decrypt_secret(tenant.gemini_api_key_enc)
    gemini = GeminiClientWrapper(api_key=api_key, model_name=tenant.gemini_model)

    conversation, _ = Conversation.objects.get_or_create(
        tenant=tenant,
        channel=channel,
        external_user_id=external_user_id,
        defaults={"user_name": user_name, "messages": []}
    )

    sources_used = []
    context_text = ""
    try:
        query_emb = gemini.embed_text(user_message)
        chunks = search_tenant_knowledge(tenant.id, query_emb, top_k=4)
        if chunks:
            context_pieces = []
            for idx, ch in enumerate(chunks, 1):
                context_pieces.append(f"[مقطع {idx}]: {ch.content}")
                sources_used.append(ch.content[:80] + "...")
            context_text = "".join(context_pieces)
    except Exception:
        context_text = ""

    kb_fallback = "لا توجد ملفات معرفة مضافة بعد. اعتمد على التعليمات العامة ولا تخترع أسعارا أو مواعيد غير مؤكدة."
    full_system_prompt = (
        f"{tenant.system_prompt}"
        f"معلومات النشاط المرجعية (قاعدة المعرفة المعتمدة):"
        f"{context_text if context_text else kb_fallback}"
        "قواعد صارمة:"
        "- التزم بالمعلومات المذكورة أعلاه فقط عند الإجابة عن الأسعار أو السياسات أو الخدمات."
        "- لا تؤكد إتمام طلب شراء أو حجز موعد إلا بعد استدعاء الأداة البرمجية المخصصة لذلك وجمع كافة البيانات المطلوبة من المستخدم."
    )

    tools = build_workflow_tools(tenant.active_workflows or [])
    history = list(conversation.messages or [])

    response = gemini.generate_chat_response(
        system_instruction=full_system_prompt,
        user_message=user_message,
        history=history,
        tools=tools
    )

    action_triggered = None
    bot_reply = ""

    if response.function_calls:
        fc = response.function_calls[0]
        args = dict(fc.args)
        action_map = {
            "submit_sales_order": ("order", "تم استلام وتسجيل طلب الشراء بنجاح! سيتواصل معك فريق المبيعات قريبا لتأكيد التفاصيل."),
            "create_booking_appointment": ("booking", "تم تسجيل طلب الحجز بنجاح! سنقوم بتأكيد الموعد معك عبر بيانات التواصل المسجلة."),
            "escalate_to_human": ("escalation", "تم تحويل طلبك إلى أحد ممثلي خدمة العملاء وسيتواصل معك في أقرب وقت.")
        }
        action_type, default_confirm = action_map.get(fc.name, ("other", "تم تنفيذ الإجراء بنجاح."))

        BotActionRecord.objects.create(
            tenant=tenant,
            action_type=action_type,
            customer_name=args.get("customer_name", user_name),
            customer_contact=args.get("customer_contact", external_user_id),
            details=args,
            status="pending"
        )
        action_triggered = {"type": action_type, "details": args}
        bot_reply = default_confirm
    else:
        bot_reply = response.text or "عذرا، لم أتمكن من صياغة رد مناسب حاليا."

    now_iso = datetime.now(timezone.utc).isoformat()
    history.append({"role": "user", "content": user_message, "timestamp": now_iso})
    history.append({"role": "assistant", "content": bot_reply, "timestamp": now_iso})
    conversation.messages = history
    conversation.save(update_fields=["messages", "updated_at"])

    return {
        "reply": bot_reply,
        "sources_used": sources_used,
        "action_triggered": action_triggered
    }
