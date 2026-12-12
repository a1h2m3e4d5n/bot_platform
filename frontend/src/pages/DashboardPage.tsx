import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bot, Plus, LogOut, Settings, CheckCircle2, XCircle, Trash2, Save, Activity, Sparkles, MessageCircle } from 'lucide-react';
import api from '../services/api';

interface OrganizationAccount {
  id: string;
  name: string;
  tenant_count: number;
  max_bots: number;
  platform_whatsapp_exempt: boolean;
  platform_whatsapp_bot_limit: number;
  platform_whatsapp_allowed: boolean;
  members: { email: string; role: string; is_active: boolean }[];
}

interface Tenant {
  id: string;
  name: string;
  business_type: string;
  language: string;
  is_active: boolean;
  gemini_configured: boolean;
  telegram_enabled: boolean;
  whatsapp_enabled: boolean;
  active_workflows: string[];
}

function OrganizationLimitRow({ organization, saving, onSave, onWhatsApp }: { organization: OrganizationAccount; saving: boolean; onSave: (organization: OrganizationAccount, limit: number) => void; onWhatsApp: (organization: OrganizationAccount, patch: any) => void }) {
  const [limit, setLimit] = useState(String(organization.max_bots));
  const [whatsappLimit, setWhatsappLimit] = useState(String(organization.platform_whatsapp_bot_limit));
  useEffect(() => setLimit(String(organization.max_bots)), [organization.max_bots]);
  useEffect(() => setWhatsappLimit(String(organization.platform_whatsapp_bot_limit)), [organization.platform_whatsapp_bot_limit]);
  return (
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-t border-slate-100 pt-3">
      <div>
        <div className="text-sm font-semibold text-slate-800">{organization.name}</div>
        <div className="text-xs text-slate-500">البوتات الحالية: {organization.tenant_count}</div>
        <div className={`text-xs mt-1 ${organization.platform_whatsapp_allowed ? 'text-emerald-700' : 'text-amber-700'}`}>استخدام تطبيق المنصة: {organization.platform_whatsapp_allowed ? 'مسموح' : 'غير مسموح حالياً'}</div>
      </div>
      <div className="flex flex-col sm:items-end gap-2">
        <div className="flex items-center gap-2">
        <label className="text-xs text-slate-600">الحد الأقصى</label>
        <input type="number" min="1" max="1000" value={limit} onChange={(e) => setLimit(e.target.value)} className="w-20 border border-slate-300 rounded-lg px-2 py-1.5 text-sm" />
        <button onClick={() => onSave(organization, Number(limit))} disabled={saving} className="flex items-center gap-1 bg-slate-900 text-white rounded-lg px-3 py-2 text-xs disabled:opacity-50">
          <Save className="w-3.5 h-3.5" />{saving ? 'حفظ...' : 'حفظ'}
        </button>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={organization.platform_whatsapp_exempt} onChange={(e) => onWhatsApp(organization, { platform_whatsapp_exempt: e.target.checked })} />
            استثناء دائم من المنع العام
          </label>
          <label className="flex items-center gap-1.5">
            حد بوتات تطبيق المنصة
            <input type="number" min="0" max="1000" value={whatsappLimit} onChange={(e) => setWhatsappLimit(e.target.value)} onBlur={() => { const n = Number(whatsappLimit); if (Number.isInteger(n) && n >= 0 && n <= 1000 && n !== organization.platform_whatsapp_bot_limit) onWhatsApp(organization, { platform_whatsapp_bot_limit: n }); }} className="w-16 border rounded px-1.5 py-1" />
            <span className="text-slate-500">0 = بلا حد</span>
          </label>
        </div>
      </div>
    </div>
  );
}

export default function DashboardPage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [activityDays, setActivityDays] = useState<{ label: string; conversations: number; actions: number; total: number }[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [businessType, setBusinessType] = useState('sales');
  const [language, setLanguage] = useState('ar');
  const [newWhatsappMode, setNewWhatsappMode] = useState<'platform' | 'own_per_bot' | 'own_shared'>('own_per_bot');
  const [newMetaAppId, setNewMetaAppId] = useState('');
  const [newMetaAppSecret, setNewMetaAppSecret] = useState('');
  const [newMetaVerifyToken, setNewMetaVerifyToken] = useState('');
  const [platformWhatsappAllowed, setPlatformWhatsappAllowed] = useState(false);
  const [creating, setCreating] = useState(false);
  const [isPlatformAdmin, setIsPlatformAdmin] = useState(false);
  const [botLimit, setBotLimit] = useState(1);
  const [ownedBotCount, setOwnedBotCount] = useState(0);
  const [organizations, setOrganizations] = useState<OrganizationAccount[]>([]);
  const [savingLimit, setSavingLimit] = useState<string | null>(null);
  const [waSettings, setWaSettings] = useState<any>({ access_mode: 'deny_keep', app_id: '', app_secret_configured: false, verify_token_configured: false });
  const [waAppId, setWaAppId] = useState('');
  const [waAppSecret, setWaAppSecret] = useState('');
  const [waVerifyToken, setWaVerifyToken] = useState('');
  const [savingWa, setSavingWa] = useState(false);
  const navigate = useNavigate();

  const loadTenants = async () => {
    setLoading(true);
    setError('');
    try {
      const [tenantsRes, userRes] = await Promise.all([api.get('/tenants/'), api.get('/auth/me')]);
      const loadedTenants = Array.isArray(tenantsRes.data) ? tenantsRes.data : [];
      setTenants(loadedTenants);

      // Build the activity chart from the conversations and actions already
      // available through the tenant-scoped API endpoints.
      const activityResults = await Promise.all(loadedTenants.map(async (tenant) => {
        try {
          const [conversationsRes, actionsRes] = await Promise.all([
            api.get(`/tenants/${tenant.id}/conversations`),
            api.get(`/tenants/${tenant.id}/actions`),
          ]);
          return {
            conversations: Array.isArray(conversationsRes.data) ? conversationsRes.data : [],
            actions: Array.isArray(actionsRes.data) ? actionsRes.data : [],
          };
        } catch {
          return { conversations: [], actions: [] };
        }
      }));
      const dayKeys = Array.from({ length: 7 }, (_, index) => {
        const date = new Date();
        date.setHours(0, 0, 0, 0);
        date.setDate(date.getDate() - (6 - index));
        return date;
      });
      const toDayKey = (value: string | null | undefined) => {
        if (!value) return '';
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return '';
        date.setHours(0, 0, 0, 0);
        return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
      };
      setActivityDays(dayKeys.map((date) => {
        const key = toDayKey(date.toISOString());
        const conversations = activityResults.reduce((sum, result) => sum + result.conversations.filter((item: any) => toDayKey(item.updated_at) === key).length, 0);
        const actions = activityResults.reduce((sum, result) => sum + result.actions.filter((item: any) => toDayKey(item.created_at) === key).length, 0);
        return { label: date.toLocaleDateString('ar', { weekday: 'short' }), conversations, actions, total: conversations + actions };
      }));

      const platformAdmin = Boolean(userRes.data?.is_platform_admin);
      setIsPlatformAdmin(platformAdmin);
      const ownOrganization = userRes.data?.organizations?.[0];
      setBotLimit(Number(ownOrganization?.bot_limit ?? 1));
      setPlatformWhatsappAllowed(Boolean(ownOrganization?.platform_whatsapp_allowed));
      setOwnedBotCount(Number(ownOrganization?.bot_count ?? loadedTenants.length));
      if (platformAdmin) {
        const [accountsRes, waRes] = await Promise.all([api.get('/admin/accounts'), api.get('/admin/whatsapp-platform')]);
        setOrganizations(Array.isArray(accountsRes.data) ? accountsRes.data : []);
        setWaSettings(waRes.data);
        setWaAppId(waRes.data?.app_id || '');
        setPlatformWhatsappAllowed(['allow_one', 'allow_all'].includes(waRes.data?.access_mode));
      }
    } catch (err: any) {
      setError(err.response?.data?.detail || 'تعذر تحميل قائمة العملاء');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadTenants();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    setError('');
    try {
      const res = await api.post('/tenants/', {
        name: name.trim(),
        business_type: businessType,
        language,
      });
      if (newWhatsappMode === 'own_shared' && newMetaAppSecret.trim() && newMetaVerifyToken.trim()) {
        await api.put('/organizations/whatsapp-app', {
          organization_id: res.data.organization_id,
          app_id: newMetaAppId.trim(),
          apply_to_all_bots: true,
          ...(newMetaAppSecret.trim() ? { app_secret: newMetaAppSecret.trim() } : {}),
          verify_token: newMetaVerifyToken.trim(),
        });
      }
      if (newWhatsappMode !== 'own_per_bot' || newMetaAppId.trim() || newMetaAppSecret.trim()) {
        await api.put(`/tenants/${res.data.id}/secrets`, {
          whatsapp_app_mode: newWhatsappMode,
          ...(newWhatsappMode === 'own_per_bot' ? { whatsapp_app_id: newMetaAppId.trim(), ...(newMetaAppSecret.trim() ? { whatsapp_app_secret: newMetaAppSecret.trim() } : {}), ...(newMetaVerifyToken.trim() ? { whatsapp_verify_token: newMetaVerifyToken.trim() } : {}) } : {}),
        });
      }
      setName('');
      setNewMetaAppId('');
      setNewMetaAppSecret('');
      setNewMetaVerifyToken('');
      setNewWhatsappMode('own_per_bot');
      setShowCreate(false);
      navigate(`/tenants/${res.data.id}`);
    } catch (err: any) {
      if (err.response?.data?.code === 'bot_limit_reached') {
        setOwnedBotCount(Number(err.response.data.bot_count ?? botLimit));
        setShowCreate(false);
      }
      setError(err.response?.data?.detail || 'فشل إنشاء مساحة العميل');
    } finally {
      setCreating(false);
    }
  };

  const handleSaveLimit = async (organization: OrganizationAccount, nextLimit: number) => {
    if (!Number.isInteger(nextLimit) || nextLimit < 1 || nextLimit > 1000) {
      setError('حد البوتات يجب أن يكون رقماً صحيحاً بين 1 و1000');
      return;
    }
    setSavingLimit(organization.id);
    setError('');
    try {
      const res = await api.patch(`/admin/accounts/${organization.id}`, { max_bots: nextLimit });
      setOrganizations((items) => items.map((item) => item.id === organization.id ? { ...item, max_bots: res.data.max_bots } : item));
    } catch (err: any) {
      setError(err.response?.data?.detail || 'تعذر تحديث حد البوتات');
    } finally {
      setSavingLimit(null);
    }
  };

  const handleSavePlatformWhatsApp = async (accessMode: string) => {
    setSavingWa(true);
    setError('');
    try {
      const payload: any = { access_mode: accessMode, app_id: waAppId.trim() };
      if (waAppSecret.trim()) payload.app_secret = waAppSecret.trim();
      if (waVerifyToken.trim()) payload.verify_token = waVerifyToken.trim();
      const res = await api.put('/admin/whatsapp-platform', payload);
      setWaSettings(res.data);
      setWaAppSecret('');
      setWaVerifyToken('');
    } catch (err: any) {
      setError(err.response?.data?.detail || 'تعذر تحديث إعدادات تطبيق WhatsApp الخاص بالمنصة');
    } finally {
      setSavingWa(false);
    }
  };

  const handleOrganizationWhatsApp = async (organization: OrganizationAccount, patch: any) => {
    try {
      const res = await api.patch(`/admin/accounts/${organization.id}`, patch);
      setOrganizations((items) => items.map((item) => item.id === organization.id ? { ...item, ...res.data } : item));
    } catch (err: any) {
      setError(err.response?.data?.detail || 'تعذر تحديث صلاحية WhatsApp للعميل');
    }
  };

  const handleDelete = async (tenantId: string, tenantName: string) => {
    if (!window.confirm(`هل أنت متأكد من حذف مساحة العميل "${tenantName}" وجميع بياناته؟`)) return;
    try {
      await api.delete(`/tenants/${tenantId}`);
      setTenants((prev) => prev.filter((t) => t.id !== tenantId));
      setOwnedBotCount((count) => Math.max(0, count - 1));
    } catch (err: any) {
      setError(err.response?.data?.detail || 'فشل حذف العميل');
    }
  };

  const handleLogout = () => {
    localStorage.removeItem('token');
    navigate('/login', { replace: true });
  };

  return (
    <div className="min-h-screen bg-slate-50 app-shell" dir="rtl">
      <header className="bg-white border-b border-slate-200 px-6 py-4 flex items-center justify-between app-header">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-blue-600 text-white flex items-center justify-center">
            <Bot className="w-6 h-6" />
          </div>
          <div>
            <h1 className="text-lg font-bold text-slate-800">لوحة التحكم الرئيسية</h1>
            <p className="text-xs text-slate-500">إدارة مساحات العملاء الفارغة وتخصيص البوتات</p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          {(isPlatformAdmin || (!loading && ownedBotCount < botLimit)) && (
            <button
              onClick={() => setShowCreate((v) => !v)}
              className="flex items-center gap-2 bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 transition"
            >
              <Plus className="w-4 h-4" />
              <span>إضافة عميل جديد</span>
            </button>
          )}
          <button
            onClick={handleLogout}
            className="flex items-center gap-2 border border-slate-300 text-slate-700 px-3 py-2 rounded-lg text-sm hover:bg-slate-100 transition"
          >
            <LogOut className="w-4 h-4" />
            <span>خروج</span>
          </button>
        </div>
      </header>

      <main className="max-w-6xl mx-auto p-6 space-y-6 app-container">
        {error && (
          <div className="p-4 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">
            {error}
          </div>
        )}

        {!isPlatformAdmin && !loading && (
          <div className="bg-blue-50 border border-blue-100 text-blue-800 rounded-xl px-4 py-3 text-sm">
            عدد البوتات: {ownedBotCount} من {botLimit} المسموح بها لحسابك.
            {ownedBotCount >= botLimit && <span className="block mt-1 font-semibold">وصلت إلى الحد المسموح به لإنشاء البوتات.</span>}
          </div>
        )}

        {!loading && (
          <section className="dashboard-overview" aria-label="ملخص المنصة">
            <div className="overview-heading">
              <div><span className="eyebrow">نظرة عامة</span><h2>ملخص مساحة العمل</h2><p>مؤشرات سريعة عن البوتات والقنوات والإعدادات.</p></div>
              <span className="overview-live"><span /> البيانات الحالية</span>
            </div>
            <div className="overview-grid">
              <div className="overview-card">
                <span className="overview-icon icon-indigo"><Bot /></span>
                <div className="overview-card-content"><span className="overview-label">إجمالي البوتات</span><strong>{tenants.length}</strong><small>مساحات العملاء المسجلة</small></div>
              </div>
              <div className="overview-card">
                <span className="overview-icon icon-green"><Activity /></span>
                <div className="overview-card-content"><span className="overview-label">البوتات النشطة</span><strong>{tenants.filter((t) => t.is_active).length}</strong><small>مفعّلة حالياً</small></div>
              </div>
              <div className="overview-card">
                <span className="overview-icon icon-violet"><Sparkles /></span>
                <div className="overview-card-content"><span className="overview-label">إعداد Gemini</span><strong>{tenants.filter((t) => t.gemini_configured).length}</strong><small>مفتاح الذكاء الاصطناعي مضبوط</small></div>
              </div>
              <div className="overview-card">
                <span className="overview-icon icon-cyan"><MessageCircle /></span>
                <div className="overview-card-content"><span className="overview-label">القنوات المفعلة</span><strong>{tenants.reduce((n, t) => n + Number(t.telegram_enabled) + Number(t.whatsapp_enabled), 0)}</strong><small>تلجرام وواتساب</small></div>
              </div>
            </div>
            <div className="overview-activity">
              <div className="overview-activity-heading">
                <div><h3>نشاط المنصة</h3><p>المحادثات والإجراءات المسجلة خلال آخر 7 أيام</p></div>
                <span className="overview-period">آخر 7 أيام</span>
              </div>
              <div className="activity-chart" role="img" aria-label="مخطط نشاط المحادثات والإجراءات خلال آخر سبعة أيام">
                {activityDays.map((day) => {
                  const max = Math.max(1, ...activityDays.map((item) => item.total));
                  const conversationHeight = day.total ? (day.conversations / max) * 100 : 0;
                  const actionHeight = day.total ? (day.actions / max) * 100 : 0;
                  return (
                    <div className="activity-day" key={day.label} title={`${day.label}: ${day.conversations} محادثة، ${day.actions} إجراء`}>
                      <strong>{day.total}</strong>
                      <div className="activity-bar-track">
                        <span className="activity-bar-conversations" style={{ height: `${conversationHeight}%` }} />
                        <span className="activity-bar-actions" style={{ height: `${actionHeight}%` }} />
                      </div>
                      <small>{day.label}</small>
                    </div>
                  );
                })}
              </div>
              <div className="activity-legend"><span><i className="legend-conversations" /> المحادثات</span><span><i className="legend-actions" /> الطلبات والحجوزات</span></div>
            </div>
          </section>
        )}

        {isPlatformAdmin && (
          <section className="bg-white border border-slate-200 rounded-2xl p-5 shadow-sm space-y-4">
            <div>
              <h2 className="font-bold text-slate-800">إدارة تطبيق WhatsApp الخاص بالمنصة</h2>
              <p className="text-xs text-slate-500 mt-1">تتحكم هذه الأزرار في استخدام تطبيق Meta المشترك فقط. البوتات التي تستخدم تطبيق العميل الخاص لا تتأثر.</p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div><label className="block text-xs mb-1 text-slate-600">Meta App ID</label><input value={waAppId} onChange={(e) => setWaAppId(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" placeholder="Meta App ID" /></div>
              <div><label className="block text-xs mb-1 text-slate-600">Meta App Secret</label><input type="password" value={waAppSecret} onChange={(e) => setWaAppSecret(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" placeholder={waSettings.app_secret_configured ? 'محفوظ؛ أدخل قيمة جديدة للتغيير' : 'Meta App Secret'} /></div>
              <div><label className="block text-xs mb-1 text-slate-600">Webhook Verify Token</label><input type="password" value={waVerifyToken} onChange={(e) => setWaVerifyToken(e.target.value)} className="w-full border rounded-lg px-3 py-2 text-sm" placeholder={waSettings.verify_token_configured ? 'محفوظ؛ أدخل قيمة جديدة للتغيير' : 'Webhook Verify Token'} /></div>
            </div>
            <div className="flex flex-wrap gap-2">
              <button disabled={savingWa} onClick={() => handleSavePlatformWhatsApp('allow_one')} className="bg-emerald-700 text-white rounded-lg px-3 py-2 text-xs disabled:opacity-50">السماح للجميع ببوت واحد لكل عميل</button>
              <button disabled={savingWa} onClick={() => handleSavePlatformWhatsApp('allow_all')} className="bg-emerald-700 text-white rounded-lg px-3 py-2 text-xs disabled:opacity-50">السماح للجميع بعدة بوتات</button>
              <button disabled={savingWa} onClick={() => handleSavePlatformWhatsApp('deny_keep')} className="bg-amber-600 text-white rounded-lg px-3 py-2 text-xs disabled:opacity-50">منع الجميع دون إيقاف المشغّل</button>
              <button disabled={savingWa} onClick={() => handleSavePlatformWhatsApp('deny_stop')} className="bg-red-700 text-white rounded-lg px-3 py-2 text-xs disabled:opacity-50">منع الجميع مع إيقاف المشغّل</button>
            </div>
            <p className="text-xs text-slate-500">الحالة الحالية: {waSettings.access_mode === 'allow_one' ? 'السماح ببوت واحد' : waSettings.access_mode === 'allow_all' ? 'السماح بعدة بوتات' : waSettings.access_mode === 'deny_stop' ? 'إيقاف الخدمة المشتركة لغير المستثنين' : 'منع الاستخدام مع إبقاء الخدمة جاهزة'}.</p>
            <p className="text-xs text-slate-500">رابط Webhook لتطبيق المنصة: {window.location.origin}/api/v1/webhooks/whatsapp/platform</p>
          </section>
        )}

        {isPlatformAdmin && organizations.length > 0 && (
          <section className="bg-white border border-slate-200 rounded-2xl p-5 shadow-sm space-y-3">
            <div>
              <h2 className="font-bold text-slate-800">حدود البوتات للعملاء</h2>
              <p className="text-xs text-slate-500 mt-1">الحد الافتراضي لكل مؤسسة جديدة هو بوت واحد. يمكنك تغييره لكل عميل من هنا.</p>
            </div>
            <div className="space-y-3">
              {organizations.map((org) => (
                <OrganizationLimitRow key={org.id} organization={org} saving={savingLimit === org.id} onSave={handleSaveLimit} onWhatsApp={handleOrganizationWhatsApp} />
              ))}
            </div>
          </section>
        )}

        {showCreate && (
          <form onSubmit={handleCreate} className="bg-white p-6 rounded-2xl border border-slate-200 shadow-sm space-y-4">
            <h2 className="text-base font-bold text-slate-800">إنشاء مساحة عميل جديدة (تبدأ فارغة)</h2>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">اسم العميل أو النشاط</label>
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="مثال: عيادة الشفاء أو متجر الأناقة"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">نوع النشاط الأساسي</label>
                <select
                  value={businessType}
                  onChange={(e) => setBusinessType(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 bg-white"
                >
                  <option value="sales">مبيعات وطلبات</option>
                  <option value="booking">حجوزات ومواعيد</option>
                  <option value="support">خدمة عملاء ودعم</option>
                  <option value="awareness">توعية ومعلومات</option>
                  <option value="general">متعدد المهام / عام</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">لغة البوت</label>
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 bg-white"
                >
                  <option value="ar">العربية (ar)</option>
                  <option value="en">الإنجليزية (en)</option>
                </select>
              </div>
            </div>
            <div className="border-t border-slate-100 pt-4 space-y-3">
              <h3 className="font-semibold text-sm text-slate-800">إعداد تطبيق Meta للبوت</h3>
              <select value={newWhatsappMode} onChange={(e) => setNewWhatsappMode(e.target.value as any)} className="w-full border border-slate-300 rounded-lg px-3 py-2 bg-white text-sm">
                <option value="own_per_bot">تطبيق Meta خاص بهذا البوت</option>
                <option value="own_shared">تطبيق Meta واحد لجميع بوتات المؤسسة</option>
                <option value="platform" disabled={!platformWhatsappAllowed}>تطبيق Meta الخاص بالمنصة (يتطلب موافقة مالك المنصة)</option>
              </select>
              {newWhatsappMode !== 'platform' && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <input value={newMetaAppId} onChange={(e) => setNewMetaAppId(e.target.value)} placeholder="Meta App ID (اختياري)" className="border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                  <input type="password" value={newMetaAppSecret} onChange={(e) => setNewMetaAppSecret(e.target.value)} placeholder="Meta App Secret (اختياري ويمكن إدخاله لاحقاً)" className="border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                  <input type="password" value={newMetaVerifyToken} onChange={(e) => setNewMetaVerifyToken(e.target.value)} placeholder="Webhook Verify Token (اختياري ويمكن إدخاله لاحقاً)" className="border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
              )}
              <p className="text-xs text-slate-500">يمكنك إدخال بيانات التطبيق الآن أو استكمال إعداد WhatsApp لاحقاً من صفحة إعدادات البوت. عند اختيار التطبيق المشترك تُحفظ بيانات التطبيق على مستوى المؤسسة.</p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm"
              >
                إلغاء
              </button>
              <button
                type="submit"
                disabled={creating}
                className="px-5 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
              >
                {creating ? 'جاري الإنشاء...' : 'إنشاء وفتح إعدادات العميل'}
              </button>
            </div>
          </form>
        )}

        {loading ? (
          <div className="text-center py-12 text-slate-500">جاري تحميل العملاء...</div>
        ) : tenants.length === 0 ? (
          <div className="bg-white border border-dashed border-slate-300 rounded-2xl p-12 text-center space-y-3">
            <Bot className="w-12 h-12 text-slate-400 mx-auto" />
            <h2 className="text-lg font-bold text-slate-700">لا يوجد عملاء مسجلون حالياً</h2>
            <p className="text-sm text-slate-500 max-w-md mx-auto">
              المنصة تبدأ فارغة تماماً. اضغط على «إضافة عميل جديد» لإنشاء مساحة مستقلة ثم أضف مفتاح Gemini ومصادر المعرفة والمهام والقنوات.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {tenants.map((t) => (
              <div key={t.id} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm flex flex-col justify-between space-y-4 tenant-card">
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-base font-bold text-slate-800">{t.name}</h3>
                    <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${t.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>
                      {t.is_active ? 'نشط' : 'متوقف'}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500">النوع: {t.business_type} • اللغة: {t.language}</p>

                  <div className="pt-2 space-y-1.5 text-xs">
                    <div className="flex items-center gap-1.5">
                      {t.gemini_configured ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                      ) : (
                        <XCircle className="w-4 h-4 text-amber-500" />
                      )}
                      <span>مفتاح Gemini API: {t.gemini_configured ? 'مضبوط' : 'غير مضبوط'}</span>
                    </div>
                    <div className="text-slate-600">
                      القنوات: {t.telegram_enabled ? 'تلجرام ✓' : 'تلجرام —'} | {t.whatsapp_enabled ? 'واتساب ✓' : 'واتساب —'}
                    </div>
                  </div>
                </div>

                <div className="pt-3 border-t border-slate-100 flex items-center justify-between gap-2">
                  <button
                    onClick={() => navigate(`/tenants/${t.id}`)}
                    className="flex-1 flex items-center justify-center gap-2 bg-slate-900 text-white py-2 rounded-lg text-sm hover:bg-slate-800 transition"
                  >
                    <Settings className="w-4 h-4" />
                    <span>إدارة وتخصيص البوت</span>
                  </button>
                  <button
                    onClick={() => handleDelete(t.id, t.name)}
                    title="حذف العميل"
                    className="p-2 text-red-600 hover:bg-red-50 rounded-lg transition"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
