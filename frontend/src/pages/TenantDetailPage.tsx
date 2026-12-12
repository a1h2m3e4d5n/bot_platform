import React, { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowRight, Key, FileText, Workflow, MessageSquare, Send, ShieldCheck, ClipboardList, Search, Users, Clock3, RefreshCw, MessageCircle, UserRound } from 'lucide-react';
import api from '../services/api';

export default function TenantDetailPage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const navigate = useNavigate();

  const [activeTab, setActiveTab] = useState<'settings' | 'secrets' | 'knowledge' | 'chat' | 'conversations' | 'logs' | 'usage'>('settings');
  const [tenant, setTenant] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');
  const [errMsg, setErrMsg] = useState('');

  // Settings & Workflows
  const [name, setName] = useState('');
  const [systemPrompt, setSystemPrompt] = useState('');
  const [isActive, setIsActive] = useState(true);
  const [workflows, setWorkflows] = useState<string[]>([]);

  // Secrets & Channels
  const [geminiApiKey, setGeminiApiKey] = useState('');
  const [geminiModel, setGeminiModel] = useState('gemini-2.5-flash');
  const [telegramToken, setTelegramToken] = useState('');
  const [telegramEnabled, setTelegramEnabled] = useState(false);
  const [whatsappToken, setWhatsappToken] = useState('');
  const [whatsappPhoneId, setWhatsappPhoneId] = useState('');
  const [whatsappVerifyToken, setWhatsappVerifyToken] = useState('');
  const [whatsappEnabled, setWhatsappEnabled] = useState(false);
  const [whatsappAppMode, setWhatsappAppMode] = useState<'platform' | 'own_per_bot' | 'own_shared'>('own_per_bot');
  const [whatsappAppId, setWhatsappAppId] = useState('');
  const [whatsappAppSecret, setWhatsappAppSecret] = useState('');
  const [whatsappSharedVerifyToken, setWhatsappSharedVerifyToken] = useState('');
  const [whatsappSharedConfigured, setWhatsappSharedConfigured] = useState(false);
  const [whatsappSharedVerifyConfigured, setWhatsappSharedVerifyConfigured] = useState(false);

  // Knowledge
  const [sources, setSources] = useState<any[]>([]);
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [urlTitle, setUrlTitle] = useState('');
  const [urlValue, setUrlValue] = useState('');
  const [textTitle, setTextTitle] = useState('');
  const [textContent, setTextContent] = useState('');

  // Test Chat
  const [chatInput, setChatInput] = useState('');
  const [chatHistory, setChatHistory] = useState<{ role: string; content: string; sources?: string[]; action?: any }[]>([]);
  const [sendingChat, setSendingChat] = useState(false);

  // Conversations & Actions
  const [conversations, setConversations] = useState<any[]>([]);
  const [selectedConversationId, setSelectedConversationId] = useState<string | null>(null);
  const [conversationSearch, setConversationSearch] = useState('');
  const [conversationChannel, setConversationChannel] = useState('all');
  const [refreshingConversations, setRefreshingConversations] = useState(false);
  const [actions, setActions] = useState<any[]>([]);
  const [aiUsage, setAiUsage] = useState<any>(null);

  const loadTenant = async () => {
    if (!tenantId) return;
    setLoading(true);
    try {
      const [tRes, kRes] = await Promise.all([
        api.get(`/tenants/${tenantId}`),
        api.get(`/tenants/${tenantId}/knowledge/`),
      ]);
      const t = tRes.data;
      setTenant(t);
      setName(t.name || '');
      setSystemPrompt(t.system_prompt || '');
      setIsActive(Boolean(t.is_active));
      setWorkflows(Array.isArray(t.active_workflows) ? t.active_workflows : []);
      setGeminiModel(t.gemini_model || 'gemini-2.5-flash');
      setTelegramEnabled(Boolean(t.telegram_enabled));
      setWhatsappPhoneId(t.whatsapp_phone_number_id || '');
      setWhatsappVerifyToken('');
      setWhatsappEnabled(Boolean(t.whatsapp_enabled));
      setWhatsappAppMode(t.whatsapp_app_mode || 'own_per_bot');
      setWhatsappAppId(t.whatsapp_app_id || '');
      if (t.organization_id) {
        try {
          const sharedRes = await api.get(`/organizations/whatsapp-app?organization_id=${t.organization_id}`);
          setWhatsappSharedConfigured(Boolean(sharedRes.data?.app_secret_configured));
          setWhatsappSharedVerifyConfigured(Boolean(sharedRes.data?.verify_token_configured));
          setWhatsappAppId(t.whatsapp_app_mode === 'own_shared' ? (sharedRes.data?.app_id || '') : (t.whatsapp_app_id || ''));
        } catch (_) {}
      }
      setSources(Array.isArray(kRes.data) ? kRes.data : []);
    } catch (e: any) {
      setErrMsg(e.response?.data?.detail || 'تعذر تحميل بيانات العميل');
    } finally {
      setLoading(false);
    }
  };

  const loadLogs = async () => {
    if (!tenantId) return;
    try {
      const [cRes, aRes] = await Promise.all([
        api.get(`/tenants/${tenantId}/conversations`),
        api.get(`/tenants/${tenantId}/actions`),
      ]);
      const nextConversations = Array.isArray(cRes.data) ? cRes.data : [];
      setConversations(nextConversations);
      setSelectedConversationId((current) => nextConversations.some((item: any) => item.id === current) ? current : (nextConversations[0]?.id || null));
      setActions(Array.isArray(aRes.data) ? aRes.data : []);
    } catch (_) {}
  };

  useEffect(() => {
    loadTenant();
  }, [tenantId]);

  useEffect(() => {
    if (activeTab === 'logs' || activeTab === 'conversations') loadLogs();
    if (activeTab === 'usage' && tenantId) {
      api.get(`/tenants/${tenantId}/ai-usage`).then((r) => setAiUsage(r.data)).catch(() => setAiUsage(null));
    }
    if (activeTab === 'knowledge' && tenantId) {
      api.get(`/tenants/${tenantId}/knowledge/`).then((r) => setSources(r.data || [])).catch(() => {});
    }
  }, [activeTab]);

  const updateActionStatus = async (actionId: string, nextStatus: string) => {
    if (!tenantId) return;
    try {
      await api.patch(`/tenants/${tenantId}/actions/${actionId}`, { status: nextStatus });
      await loadLogs();
      showSuccess('تم تحديث حالة الإجراء بنجاح');
    } catch (e: any) {
      showError(e.response?.data?.detail || 'تعذر تحديث حالة الإجراء');
    }
  };

  const showSuccess = (msg: string) => {
    setErrMsg('');
    setNotice(msg);
    setTimeout(() => setNotice(''), 4000);
  };

  const showError = (msg: string) => {
    setNotice('');
    setErrMsg(msg);
  };

  const toggleWorkflow = (wf: string) => {
    setWorkflows((prev) => (prev.includes(wf) ? prev.filter((x) => x !== wf) : [...prev, wf]));
  };

  const saveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await api.patch(`/tenants/${tenantId}`, {
        name,
        system_prompt: systemPrompt,
        is_active: isActive,
        active_workflows: workflows,
      });
      setTenant(res.data);
      showSuccess('تم حفظ إعدادات البوت والمهام المفعلة بنجاح');
    } catch (e: any) {
      showError(e.response?.data?.detail || 'فشل حفظ الإعدادات');
    }
  };

  const saveSecrets = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      if (whatsappAppMode === 'own_shared') {
        const sharedPayload: any = { organization_id: tenant.organization_id, app_id: whatsappAppId.trim(), apply_to_all_bots: true };
        if (whatsappAppSecret.trim()) sharedPayload.app_secret = whatsappAppSecret.trim();
        if (whatsappSharedVerifyToken.trim()) sharedPayload.verify_token = whatsappSharedVerifyToken.trim();
        const sharedRes = await api.put('/organizations/whatsapp-app', sharedPayload);
        setWhatsappSharedConfigured(Boolean(sharedRes.data?.app_secret_configured));
        setWhatsappSharedVerifyConfigured(Boolean(sharedRes.data?.verify_token_configured));
      }
      const payload: any = {
        gemini_model: geminiModel,
        telegram_enabled: telegramEnabled,
        whatsapp_phone_number_id: whatsappPhoneId,
        whatsapp_enabled: whatsappEnabled,
        whatsapp_app_mode: whatsappAppMode,
      };
      if (whatsappAppMode === 'own_per_bot') {
        payload.whatsapp_app_id = whatsappAppId.trim();
        if (whatsappAppSecret.trim()) payload.whatsapp_app_secret = whatsappAppSecret.trim();
        if (whatsappVerifyToken.trim()) payload.whatsapp_verify_token = whatsappVerifyToken.trim();
      } else if (whatsappAppMode === 'own_shared') {
        // The app secret and verification token belong to the organization, not to this bot.
      }
      if (geminiApiKey.trim()) payload.gemini_api_key = geminiApiKey.trim();
      if (telegramToken.trim()) payload.telegram_bot_token = telegramToken.trim();
      if (whatsappToken.trim()) payload.whatsapp_access_token = whatsappToken.trim();

      const res = await api.put(`/tenants/${tenantId}/secrets`, payload);
      setTenant(res.data);
      setGeminiApiKey('');
      setTelegramToken('');
      setWhatsappToken('');
      setWhatsappAppSecret('');
      setWhatsappVerifyToken('');
      setWhatsappSharedVerifyToken('');
      showSuccess('تم حفظ إعدادات WhatsApp والمفاتيح السرية بنجاح');
    } catch (e: any) {
      showError(e.response?.data?.detail || 'فشل حفظ المفاتيح');
    }
  };

  const handleRegisterTelegramWebhook = async () => {
    try {
      const res = await api.post(`/tenants/${tenantId}/telegram/register-webhook`);
      showSuccess(`تم ربط Webhook تلجرام بنجاح: ${res.data.webhook_url}`);
    } catch (e: any) {
      showError(e.response?.data?.detail || 'فشل ربط Webhook تلجرام');
    }
  };

  const handleUploadPdf = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pdfFile) return;
    const fd = new FormData();
    fd.append('file', pdfFile);
    try {
      await api.post(`/tenants/${tenantId}/knowledge/upload-pdf`, fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setPdfFile(null);
      showSuccess('تم رفع ملف PDF وبدء معالجته وفهرسته');
      const r = await api.get(`/tenants/${tenantId}/knowledge/`);
      setSources(r.data || []);
    } catch (e: any) {
      showError(e.response?.data?.detail || 'فشل رفع ملف PDF');
    }
  };

  const handleAddUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!urlValue.trim()) return;
    try {
      await api.post(`/tenants/${tenantId}/knowledge/add-url`, {
        title: urlTitle.trim() || urlValue.trim(),
        url: urlValue.trim(),
      });
      setUrlTitle('');
      setUrlValue('');
      showSuccess('تمت إضافة الرابط وبدء معالجته');
      const r = await api.get(`/tenants/${tenantId}/knowledge/`);
      setSources(r.data || []);
    } catch (e: any) {
      showError(e.response?.data?.detail || 'فشل إضافة الرابط');
    }
  };

  const handleAddText = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!textContent.trim()) return;
    try {
      await api.post(`/tenants/${tenantId}/knowledge/add-text`, {
        title: textTitle.trim() || 'نص مرجعي',
        content: textContent.trim(),
      });
      setTextTitle('');
      setTextContent('');
      showSuccess('تمت إضافة النص المرجعي وفهرسته');
      const r = await api.get(`/tenants/${tenantId}/knowledge/`);
      setSources(r.data || []);
    } catch (e: any) {
      showError(e.response?.data?.detail || 'فشل إضافة النص');
    }
  };

  const handleSendTestChat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chatInput.trim() || sendingChat) return;
    const msg = chatInput.trim();
    setChatInput('');
    setChatHistory((prev) => [...prev, { role: 'user', content: msg }]);
    setSendingChat(true);
    try {
      const res = await api.post(`/tenants/${tenantId}/test-chat`, { message: msg });
      setChatHistory((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: res.data.reply,
          sources: res.data.sources_used || [],
          action: res.data.action_triggered || null,
        },
      ]);
    } catch (e: any) {
      setChatHistory((prev) => [
        ...prev,
        { role: 'assistant', content: e.response?.data?.detail || 'حدث خطأ أثناء الاختبار' },
      ]);
    } finally {
      setSendingChat(false);
    }
  };

  if (loading) return <div className="p-8 text-center text-slate-500" dir="rtl">جاري تحميل بيانات العميل...</div>;
  if (!tenant) return <div className="p-8 text-center text-red-600" dir="rtl">{errMsg || 'العميل غير موجود'}</div>;

  const query = conversationSearch.trim().toLocaleLowerCase();
  const filteredConversations = conversations.filter((conversation) => {
    const matchesChannel = conversationChannel === 'all' || conversation.channel === conversationChannel;
    const searchable = [conversation.user_name, conversation.external_user_id, conversation.channel].filter(Boolean).join(' ').toLocaleLowerCase();
    return matchesChannel && (!query || searchable.includes(query));
  });

  const selectedConversation = conversations.find((item) => item.id === selectedConversationId) || null;
  const channelCounts = conversations.reduce((counts: Record<string, number>, item) => {
    const channel = String(item.channel || 'other').toLowerCase();
    counts[channel] = (counts[channel] || 0) + 1;
    return counts;
  }, {});
  const formatConversationDate = (value?: string) => {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('ar', { dateStyle: 'medium', timeStyle: 'short' });
  };
  const refreshConversationData = async () => {
    setRefreshingConversations(true);
    try { await loadLogs(); } finally { setRefreshingConversations(false); }
  };

  return (
    <div className="min-h-screen bg-slate-50 app-shell tenant-shell" dir="rtl">
      <header className="bg-white border-b border-slate-200 px-6 py-4 flex items-center justify-between app-header">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate('/')}
            className="p-2 rounded-lg border border-slate-200 hover:bg-slate-100"
            title="العودة للعملاء"
          >
            <ArrowRight className="w-4 h-4" />
          </button>
          <div>
            <h1 className="text-lg font-bold text-slate-800">{tenant.name}</h1>
            <p className="text-xs text-slate-500">معرّف المساحة: {tenant.id}</p>
          </div>
        </div>
      </header>

      <div className="max-w-6xl mx-auto p-6 space-y-6 app-container">
        {notice && <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-xl text-sm">{notice}</div>}
        {errMsg && <div className="p-3 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">{errMsg}</div>}

        <div className="flex flex-wrap gap-2 bg-white p-2 rounded-xl border border-slate-200 tenant-tabs">
          <button onClick={() => setActiveTab('settings')} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium ${activeTab === 'settings' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
            <Workflow className="w-4 h-4" /> التعليمات والمهام
          </button>
          <button onClick={() => setActiveTab('secrets')} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium ${activeTab === 'secrets' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
            <Key className="w-4 h-4" /> Gemini والقنوات
          </button>
          <button onClick={() => setActiveTab('knowledge')} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium ${activeTab === 'knowledge' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
            <FileText className="w-4 h-4" /> قاعدة المعرفة (PDF / روابط)
          </button>
          <button onClick={() => setActiveTab('chat')} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium ${activeTab === 'chat' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
            <MessageSquare className="w-4 h-4" /> اختبار البوت
          </button>
          <button onClick={() => setActiveTab('conversations')} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium ${activeTab === 'conversations' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
            <Users className="w-4 h-4" /> المحادثات والعملاء
          </button>
          <button onClick={() => setActiveTab('logs')} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium ${activeTab === 'logs' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
            <ClipboardList className="w-4 h-4" /> الطلبات والحجوزات
          </button>
          <button onClick={() => setActiveTab('usage')} className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium ${activeTab === 'usage' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
            <ClipboardList className="w-4 h-4" /> استهلاك الذكاء الاصطناعي
          </button>
        </div>

        {activeTab === 'settings' && (
          <form onSubmit={saveSettings} className="bg-white p-6 rounded-2xl border border-slate-200 space-y-5">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium mb-1">اسم النشاط / العميل</label>
                <input type="text" value={name} onChange={(e) => setName(e.target.value)} className="w-full border rounded-lg px-3 py-2" />
              </div>
              <div className="flex items-center gap-2 pt-6">
                <input id="is_active" type="checkbox" checked={isActive} onChange={(e) => setIsActive(e.target.checked)} className="w-4 h-4" />
                <label htmlFor="is_active" className="text-sm font-medium">تفعيل عمل البوت لهذا العميل</label>
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium mb-2">المهام المفعلة للبوت (اختر ما طلبه العميل فقط)</label>
              <div className="flex flex-wrap gap-3">
                {[
                  { id: 'sales', label: 'المبيعات واستقبال الطلبات' },
                  { id: 'booking', label: 'الحجوزات والمواعيد' },
                  { id: 'support', label: 'خدمة العملاء والتصعيد لموظف' },
                ].map((wf) => (
                  <label key={wf.id} className="flex items-center gap-2 border rounded-lg px-3 py-2 cursor-pointer bg-slate-50">
                    <input
                      type="checkbox"
                      checked={workflows.includes(wf.id)}
                      onChange={() => toggleWorkflow(wf.id)}
                    />
                    <span className="text-sm">{wf.label}</span>
                  </label>
                ))}
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium mb-1">تعليمات البوت وشخصيته وقواعد الرد</label>
              <textarea
                rows={6}
                value={systemPrompt}
                onChange={(e) => setSystemPrompt(e.target.value)}
                className="w-full border rounded-lg px-3 py-2"
              />
            </div>

            <button type="submit" className="bg-blue-600 text-white px-5 py-2.5 rounded-lg text-sm font-medium hover:bg-blue-700">
              حفظ الإعدادات
            </button>
          </form>
        )}

        {activeTab === 'secrets' && (
          <form onSubmit={saveSecrets} className="bg-white p-6 rounded-2xl border border-slate-200 space-y-6">
            <div className="space-y-3 border-b pb-5">
              <h3 className="font-bold text-slate-800 flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-blue-600" /> إعداد مفتاح Gemini API
              </h3>
              <p className="text-xs text-slate-500">
                الحالة الحالية: {tenant.gemini_configured ? `متصل (${tenant.gemini_key_masked})` : 'غير مضاف بعد'}
              </p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm mb-1">مفتاح Gemini API الجديد (اتركه فارغاً للإبقاء على الحالي)</label>
                  <input type="password" value={geminiApiKey} onChange={(e) => setGeminiApiKey(e.target.value)} placeholder="AIza..." className="w-full border rounded-lg px-3 py-2" />
                </div>
                <div>
                  <label className="block text-sm mb-1">نموذج Gemini</label>
                  <input type="text" value={geminiModel} onChange={(e) => setGeminiModel(e.target.value)} className="w-full border rounded-lg px-3 py-2" />
                </div>
              </div>
            </div>

            <div className="space-y-3 border-b pb-5">
              <h3 className="font-bold text-slate-800">ربط قناة تلجرام (Telegram)</h3>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={telegramEnabled} onChange={(e) => setTelegramEnabled(e.target.checked)} />
                <span>تفعيل بوت تلجرام</span>
              </label>
              <div className="flex flex-wrap gap-3 items-center">
                <input type="password" value={telegramToken} onChange={(e) => setTelegramToken(e.target.value)} placeholder="Telegram Bot Token" className="border rounded-lg px-3 py-2 flex-1 min-w-[240px]" />
                <button type="button" onClick={handleRegisterTelegramWebhook} className="bg-slate-800 text-white px-4 py-2 rounded-lg text-sm hover:bg-slate-700">
                  تسجيل Webhook تلجرام
                </button>
              </div>
            </div>

            <div className="space-y-3 border-t pt-5">
              <h3 className="font-bold text-slate-800">ربط قناة واتساب (WhatsApp Business API)</h3>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={whatsappEnabled} onChange={(e) => setWhatsappEnabled(e.target.checked)} />
                <span>تفعيل بوت واتساب</span>
              </label>
              <div>
                <label className="block text-sm text-slate-700 mb-1">طريقة استخدام تطبيق Meta</label>
                <select value={whatsappAppMode} onChange={(e) => setWhatsappAppMode(e.target.value as any)} className="w-full md:w-2/3 border rounded-lg px-3 py-2 bg-white">
                  <option value="own_per_bot">تطبيق Meta خاص بهذا البوت فقط</option>
                  <option value="own_shared">تطبيق Meta واحد لجميع بوتات المؤسسة</option>
                  <option value="platform" disabled={!tenant?.platform_whatsapp_allowed && whatsappAppMode !== 'platform'}>تطبيق Meta الخاص بالمنصة (يتطلب موافقة مالك المنصة)</option>
                </select>
              </div>
              {whatsappAppMode === 'platform' && (
                <div className="rounded-lg bg-blue-50 border border-blue-100 p-3 text-sm text-blue-800 space-y-1">
                  <p>أنت تستخدم تطبيق Meta الخاص بالمنصة. صلاحيتك: {tenant?.platform_whatsapp_bot_limit === 0 ? 'عدة بوتات دون حد إضافي' : `${tenant?.platform_whatsapp_bot_limit || 1} بوت` }.</p>
                  <p className="text-xs break-all">Webhook URL: {tenant?.whatsapp_webhook_url}</p>
                </div>
              )}
              {whatsappAppMode === 'own_per_bot' && (
                <div className="space-y-2 rounded-lg bg-slate-50 p-3">
                  <p className="text-xs text-slate-600">بيانات تطبيق Meta هنا تخص هذا البوت فقط.</p>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <input type="text" value={whatsappAppId} onChange={(e) => setWhatsappAppId(e.target.value)} placeholder="Meta App ID" className="border rounded-lg px-3 py-2" />
                    <input type="password" value={whatsappAppSecret} onChange={(e) => setWhatsappAppSecret(e.target.value)} placeholder={tenant?.whatsapp_app_secret_configured ? 'Meta App Secret محفوظ؛ أدخل قيمة جديدة للتغيير' : 'Meta App Secret'} className="border rounded-lg px-3 py-2" />
                    <input type="password" value={whatsappVerifyToken} onChange={(e) => setWhatsappVerifyToken(e.target.value)} placeholder={tenant?.whatsapp_verify_token_configured ? 'Webhook Verify Token محفوظ؛ أدخل قيمة جديدة للتغيير' : 'Webhook Verify Token'} className="border rounded-lg px-3 py-2" />
                  </div>
                  <p className="text-xs text-slate-500 break-all">Webhook URL: {tenant?.whatsapp_webhook_url}</p>
                </div>
              )}
              {whatsappAppMode === 'own_shared' && (
                <div className="space-y-2 rounded-lg bg-slate-50 p-3">
                  <p className="text-xs text-slate-600">يتم حفظ App ID وApp Secret ورمز التحقق مرة واحدة للمؤسسة، وسيتم تحويل جميع بوتات المؤسسة لاستخدام هذا التطبيق. يبقى Access Token وPhone Number ID خاصين بكل بوت.</p>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <input type="text" value={whatsappAppId} onChange={(e) => setWhatsappAppId(e.target.value)} placeholder="Meta App ID المشترك" className="border rounded-lg px-3 py-2" />
                    <input type="password" value={whatsappAppSecret} onChange={(e) => setWhatsappAppSecret(e.target.value)} placeholder={whatsappSharedConfigured ? 'Meta App Secret المشترك محفوظ؛ أدخل قيمة جديدة للتغيير' : 'Meta App Secret المشترك'} className="border rounded-lg px-3 py-2" />
                    <input type="password" value={whatsappSharedVerifyToken} onChange={(e) => setWhatsappSharedVerifyToken(e.target.value)} placeholder={whatsappSharedVerifyConfigured ? 'Webhook Verify Token المشترك محفوظ؛ أدخل قيمة جديدة للتغيير' : 'Webhook Verify Token المشترك'} className="border rounded-lg px-3 py-2" />
                  </div>
                  <p className="text-xs text-slate-500 break-all">Webhook URL: {tenant?.whatsapp_webhook_url}</p>
                </div>
              )}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <input type="password" value={whatsappToken} onChange={(e) => setWhatsappToken(e.target.value)} placeholder="WhatsApp Access Token لهذا البوت" className="border rounded-lg px-3 py-2" />
                <input type="text" value={whatsappPhoneId} onChange={(e) => setWhatsappPhoneId(e.target.value)} placeholder="Phone Number ID" className="border rounded-lg px-3 py-2" />
              </div>
            </div>

            <button type="submit" className="bg-blue-600 text-white px-5 py-2.5 rounded-lg text-sm font-medium hover:bg-blue-700">
              حفظ وتشفير المفاتيح
            </button>
          </form>
        )}

        {activeTab === 'knowledge' && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <form onSubmit={handleUploadPdf} className="bg-white p-5 rounded-2xl border border-slate-200 space-y-3">
                <h3 className="font-bold text-sm">رفع ملف PDF</h3>
                <input type="file" accept=".pdf" onChange={(e) => setPdfFile(e.target.files?.[0] || null)} className="text-xs w-full" />
                <button type="submit" disabled={!pdfFile} className="w-full bg-blue-600 text-white py-2 rounded-lg text-sm disabled:opacity-50">
                  رفع وفهرسة PDF
                </button>
              </form>

              <form onSubmit={handleAddUrl} className="bg-white p-5 rounded-2xl border border-slate-200 space-y-3">
                <h3 className="font-bold text-sm">إضافة رابط موقع / صفحة</h3>
                <input type="text" value={urlTitle} onChange={(e) => setUrlTitle(e.target.value)} placeholder="عنوان المصدر (اختياري)" className="w-full border rounded-lg px-3 py-1.5 text-sm" />
                <input type="url" value={urlValue} onChange={(e) => setUrlValue(e.target.value)} placeholder="https://example.com" className="w-full border rounded-lg px-3 py-1.5 text-sm" required />
                <button type="submit" className="w-full bg-blue-600 text-white py-2 rounded-lg text-sm">
                  إضافة وفهرسة الرابط
                </button>
              </form>

              <form onSubmit={handleAddText} className="bg-white p-5 rounded-2xl border border-slate-200 space-y-3">
                <h3 className="font-bold text-sm">إضافة نص أو أسعار أو سياسات</h3>
                <input type="text" value={textTitle} onChange={(e) => setTextTitle(e.target.value)} placeholder="عنوان النص" className="w-full border rounded-lg px-3 py-1.5 text-sm" />
                <textarea rows={2} value={textContent} onChange={(e) => setTextContent(e.target.value)} placeholder="اكتب المعلومات المرجعية هنا..." className="w-full border rounded-lg px-3 py-1.5 text-sm" required />
                <button type="submit" className="w-full bg-blue-600 text-white py-2 rounded-lg text-sm">
                  حفظ وفهرسة النص
                </button>
              </form>
            </div>

            <div className="bg-white p-5 rounded-2xl border border-slate-200 space-y-3">
              <h3 className="font-bold text-slate-800">مصادر المعرفة المضافة للعميل ({sources.length})</h3>
              {sources.length === 0 ? (
                <p className="text-sm text-slate-500">لا توجد مصادر معرفة مضافة لهذا العميل بعد.</p>
              ) : (
                <div className="divide-y">
                  {sources.map((s) => (
                    <div key={s.id} className="py-3 flex items-center justify-between text-sm">
                      <div>
                        <span className="font-semibold">{s.title}</span>
                        <span className="text-xs text-slate-500 mr-2">({s.source_type} • {s.chunks_count} مقاطع)</span>
                        {s.error_message && <p className="text-xs text-red-600 mt-1">{s.error_message}</p>}
                      </div>
                      <span className={`text-xs px-2.5 py-1 rounded-full ${s.status === 'ready' ? 'bg-emerald-50 text-emerald-700' : s.status === 'failed' ? 'bg-red-50 text-red-700' : 'bg-amber-50 text-amber-700'}`}>
                        {s.status}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === 'chat' && (
          <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
            <div className="h-96 overflow-y-auto space-y-3 p-3 bg-slate-50 rounded-xl border">
              {chatHistory.length === 0 ? (
                <div className="text-center text-slate-400 text-sm py-20">ابدأ تجربة المحادثة مع البوت للتحقق من إجاباته من قاعدة المعرفة وتنفيذ المهام.</div>
              ) : (
                chatHistory.map((m, i) => (
                  <div key={i} className={`flex flex-col ${m.role === 'user' ? 'items-start' : 'items-end'}`}>
                    <div className={`max-w-xl px-4 py-2.5 rounded-2xl text-sm whitespace-pre-wrap ${m.role === 'user' ? 'bg-blue-600 text-white' : 'bg-white border text-slate-800'}`}>
                      {m.content}
                    </div>
                    {m.action && (
                      <div className="text-xs bg-emerald-50 text-emerald-800 border border-emerald-200 px-3 py-1 rounded-lg mt-1">
                        تم تسجيل إجراء: {m.action.type}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
            <form onSubmit={handleSendTestChat} className="flex gap-2">
              <input
                type="text"
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                placeholder="اكتب رسالة لاختبار البوت..."
                className="flex-1 border rounded-xl px-4 py-2.5 text-sm"
              />
              <button type="submit" disabled={sendingChat} className="bg-blue-600 text-white px-5 py-2.5 rounded-xl text-sm flex items-center gap-2 hover:bg-blue-700 disabled:opacity-50">
                <Send className="w-4 h-4" />
                <span>{sendingChat ? 'جاري الرد...' : 'إرسال'}</span>
              </button>
            </form>
          </div>
        )}

        {activeTab === 'usage' && (
          <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-5">
            <div>
              <h3 className="font-bold text-slate-800">استهلاك الذكاء الاصطناعي</h3>
              <p className="text-xs text-slate-500 mt-1">الأرقام مبنية على بيانات الاستخدام التي يعيدها مزود النموذج، وقد لا تتوفر لبعض الطلبات.</p>
            </div>
            {!aiUsage ? (
              <p className="text-sm text-slate-500">لا تتوفر بيانات استخدام حتى الآن.</p>
            ) : (
              <>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                  <div className="rounded-xl bg-slate-50 p-4"><div className="text-xs text-slate-500">عدد الطلبات</div><div className="text-xl font-bold">{aiUsage.requests || 0}</div></div>
                  <div className="rounded-xl bg-slate-50 p-4"><div className="text-xs text-slate-500">رموز الإدخال</div><div className="text-xl font-bold">{(aiUsage.prompt_tokens || 0).toLocaleString()}</div></div>
                  <div className="rounded-xl bg-slate-50 p-4"><div className="text-xs text-slate-500">رموز الإخراج</div><div className="text-xl font-bold">{(aiUsage.completion_tokens || 0).toLocaleString()}</div></div>
                  <div className="rounded-xl bg-slate-50 p-4"><div className="text-xs text-slate-500">الإجمالي</div><div className="text-xl font-bold">{(aiUsage.total_tokens || 0).toLocaleString()}</div></div>
                </div>
                <p className="text-xs text-amber-700 bg-amber-50 rounded-lg p-3">{aiUsage.cost_note}</p>
                {Array.isArray(aiUsage.by_model) && aiUsage.by_model.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="font-semibold text-sm">الاستهلاك حسب النموذج</h4>
                    {aiUsage.by_model.map((item: any) => (
                      <div key={item.model} className="flex justify-between border-b py-2 text-sm">
                        <span>{item.model} ({item.requests} طلب)</span>
                        <strong>{(item.total_tokens || 0).toLocaleString()} رمز</strong>
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {activeTab === 'conversations' && (
          <section className="conversation-workspace space-y-5">
            <div className="conversation-page-heading">
              <div><span className="conversation-eyebrow">إدارة التواصل</span><h2>المحادثات والعملاء</h2><p>تابع تواصل العملاء مع هذا البوت، وافتح أي محادثة لمراجعة الرسائل السابقة.</p></div>
              <button type="button" onClick={refreshConversationData} disabled={refreshingConversations} className="conversation-refresh"><RefreshCw className={`w-4 h-4 ${refreshingConversations ? 'animate-spin' : ''}`} /> تحديث البيانات</button>
            </div>
            <div className="conversation-stats-grid">
              <div className="conversation-stat-card"><span className="conversation-stat-icon stat-blue"><Users /></span><div><small>إجمالي المحادثات</small><strong>{conversations.length}</strong></div></div>
              <div className="conversation-stat-card"><span className="conversation-stat-icon stat-green"><MessageCircle /></span><div><small>إجمالي الرسائل المحفوظة</small><strong>{conversations.reduce((sum, item) => sum + (Array.isArray(item.messages) ? item.messages.length : 0), 0)}</strong></div></div>
              <div className="conversation-stat-card"><span className="conversation-stat-icon stat-violet"><MessageSquare /></span><div><small>قنوات التواصل</small><strong>{Object.keys(channelCounts).length}</strong></div></div>
            </div>
            <div className="conversation-layout">
              <div className="conversation-list-panel">
                <div className="conversation-list-heading">
                  <div><h3>قائمة المحادثات</h3><span>{filteredConversations.length} نتيجة</span></div>
                  <div className="conversation-search-wrap"><Search className="w-4 h-4" /><input value={conversationSearch} onChange={(e) => setConversationSearch(e.target.value)} placeholder="ابحث بالاسم أو رقم التواصل..." aria-label="البحث في المحادثات" /></div>
                  <select value={conversationChannel} onChange={(e) => setConversationChannel(e.target.value)} className="conversation-channel-select" aria-label="تصفية حسب القناة">
                    <option value="all">جميع القنوات</option>
                    {Object.keys(channelCounts).sort().map((channel) => <option key={channel} value={channel}>{channel === 'telegram' ? 'تيليجرام' : channel === 'whatsapp' ? 'واتساب' : channel}</option>)}
                  </select>
                </div>
                <div className="conversation-list-scroll">
                  {filteredConversations.length === 0 ? <div className="conversation-empty"><MessageSquare className="w-8 h-8" /><strong>{conversations.length ? 'لا توجد نتائج مطابقة' : 'لا توجد محادثات بعد'}</strong><p>{conversations.length ? 'جرّب تغيير كلمات البحث أو القناة.' : 'ستظهر المحادثات هنا عندما يبدأ العملاء بالتواصل مع البوت.'}</p></div> : filteredConversations.map((conversation) => {
                    const messages = Array.isArray(conversation.messages) ? conversation.messages : [];
                    const lastMessage = messages[messages.length - 1];
                    const isSelected = selectedConversationId === conversation.id;
                    return <button type="button" key={conversation.id} onClick={() => setSelectedConversationId(conversation.id)} className={`conversation-list-item ${isSelected ? 'selected' : ''}`}>
                      <span className="conversation-avatar"><UserRound className="w-5 h-5" /></span>
                      <span className="conversation-list-copy">
                        <span className="conversation-list-top"><strong>{conversation.user_name || 'عميل بدون اسم'}</strong><time>{formatConversationDate(conversation.updated_at)}</time></span>
                        <span className="conversation-list-sub"><span>{conversation.channel === 'telegram' ? 'تيليجرام' : conversation.channel === 'whatsapp' ? 'واتساب' : conversation.channel}</span><span>{messages.length} رسالة</span></span>
                        <span className="conversation-preview">{lastMessage?.content || conversation.external_user_id || 'لا توجد رسالة نصية'}</span>
                      </span>
                    </button>;
                  })}
                </div>
              </div>
              <div className="conversation-detail-panel">
                {selectedConversation ? <>
                  <div className="conversation-detail-header">
                    <div className="conversation-detail-person"><span className="conversation-avatar large"><UserRound className="w-6 h-6" /></span><div><h3>{selectedConversation.user_name || 'عميل بدون اسم'}</h3><p>{selectedConversation.channel === 'telegram' ? 'تيليجرام' : selectedConversation.channel === 'whatsapp' ? 'واتساب' : selectedConversation.channel} · {selectedConversation.external_user_id}</p></div></div>
                    <span className="conversation-status-label"><span /> محفوظة</span>
                  </div>
                  <div className="conversation-message-area">
                    {(Array.isArray(selectedConversation.messages) ? selectedConversation.messages : []).length === 0 ? <div className="conversation-empty"><MessageSquare className="w-8 h-8" /><p>لا توجد رسائل محفوظة لهذه المحادثة.</p></div> : (Array.isArray(selectedConversation.messages) ? selectedConversation.messages : []).map((message: any, index: number) => {
                      const isUser = message?.role === 'user';
                      return <div key={`${selectedConversation.id}-${index}`} className={`conversation-message-row ${isUser ? 'from-customer' : 'from-bot'}`}><div className="conversation-message-bubble"><span>{isUser ? 'العميل' : 'البوت'}</span><p>{String(message?.content || '')}</p>{message?.timestamp && <time><Clock3 className="w-3 h-3" />{formatConversationDate(message.timestamp)}</time>}</div></div>;
                    })}
                  </div>
                  <div className="conversation-detail-footer">يعرض النظام الرسائل المحفوظة في سجل المحادثة فقط. لا يمكن الرد على العميل من هذه الشاشة حالياً.</div>
                </> : <div className="conversation-empty detail-empty"><MessageSquare className="w-10 h-10" /><strong>اختر محادثة لعرض تفاصيلها</strong><p>ستظهر الرسائل ومعلومات قناة التواصل هنا.</p></div>}
              </div>
            </div>
            <p className="conversation-data-note">ملاحظة: يتم تعريف جهة الاتصال حالياً بواسطة معرّفها داخل قناة التواصل؛ لذلك قد يظهر الشخص نفسه كسجلين منفصلين إذا تواصل عبر تيليجرام وواتساب. هذه الشاشة تعرض سجل المحادثة المحفوظ، ولا تنشئ ملف عميل موحداً أو تسمح بإرسال ردود مباشرة.</p>
          </section>
        )}

        {activeTab === 'logs' && (
          <div className="grid grid-cols-1 gap-6">
            <div className="bg-white p-5 rounded-2xl border border-slate-200 space-y-3">
              <h3 className="font-bold text-slate-800">الطلبات والحجوزات والتصعيدات ({actions.length})</h3>
              {actions.length === 0 ? (
                <p className="text-sm text-slate-500">لا توجد إجراءات مسجلة بعد.</p>
              ) : (
                <div className="space-y-2">
                  {actions.map((a) => (
                    <div key={a.id} className="p-3 rounded-xl border bg-slate-50 text-xs space-y-1">
                      <div className="font-bold text-slate-800">النوع: {a.action_type} • الحالة: {a.status}</div>
                      <div>العميل: {a.customer_name || '—'} | التواصل: {a.customer_contact || '—'}</div>
                      <pre className="text-[11px] text-slate-600 overflow-x-auto">{JSON.stringify(a.details, null, 2)}</pre>
                      { !['completed', 'cancelled', 'rejected'].includes(a.status) && (
                        <div className="flex flex-wrap gap-2 pt-2">
                          <button onClick={() => updateActionStatus(a.id, 'confirmed')} className="rounded-lg bg-blue-600 px-3 py-1.5 text-white">تأكيد</button>
                          <button onClick={() => updateActionStatus(a.id, 'completed')} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-white">إكمال</button>
                          <button onClick={() => updateActionStatus(a.id, 'rejected')} className="rounded-lg bg-rose-600 px-3 py-1.5 text-white">رفض</button>
                          <button onClick={() => updateActionStatus(a.id, 'cancelled')} className="rounded-lg border border-slate-300 px-3 py-1.5 text-slate-700">إلغاء</button>
                        </div>
                      )}
                      {a.resolution_note && <p className="text-slate-500">ملاحظة: {a.resolution_note}</p>}
                    </div>
                  ))}
                </div>
              )}
            </div>


          </div>
        )}
      </div>
    </div>
  );
}
