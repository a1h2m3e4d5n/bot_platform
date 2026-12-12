import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Bot, Building2, Lock, Mail } from 'lucide-react';
import api from '../services/api';

export default function RegisterPage() {
  const [organizationName, setOrganizationName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError('');
    if (password !== confirmPassword) {
      setError('كلمتا المرور غير متطابقتين');
      return;
    }
    setLoading(true);
    try {
      const response = await api.post('/auth/register', {
        organization_name: organizationName.trim(),
        email: email.trim(),
        password,
      });
      localStorage.setItem('token', response.data.access_token);
      navigate('/', { replace: true });
    } catch (err: any) {
      setError(err.response?.data?.detail || 'تعذر إنشاء الحساب، يرجى المحاولة مجدداً');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-900 via-slate-800 to-blue-950 p-4 auth-shell" dir="rtl">
      <form onSubmit={handleSubmit} className="bg-white p-8 rounded-2xl shadow-xl w-full max-w-lg space-y-5 auth-card">
        <div className="text-center space-y-2">
          <div className="w-14 h-14 mx-auto rounded-2xl bg-blue-600 text-white flex items-center justify-center"><Bot className="w-8 h-8" /></div>
          <h1 className="text-2xl font-bold text-slate-800">إنشاء حساب جديد</h1>
          <p className="text-sm text-slate-500">أنشئ مساحة عمل مستقلة لإدارة بوتات نشاطك</p>
        </div>
        {error && <div className="p-3 bg-red-50 border border-red-200 text-red-700 rounded-lg text-sm">{error}</div>}
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1">اسم المؤسسة أو النشاط</label>
          <div className="relative">
            <input value={organizationName} onChange={(e) => setOrganizationName(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-3 py-2.5 pr-10" placeholder="مثال: متجر الأناقة" required maxLength={255} />
            <Building2 className="w-4 h-4 text-slate-400 absolute right-3 top-3.5" />
          </div>
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1">البريد الإلكتروني</label>
          <div className="relative">
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-3 py-2.5 pr-10" placeholder="name@example.com" autoComplete="email" required />
            <Mail className="w-4 h-4 text-slate-400 absolute right-3 top-3.5" />
          </div>
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1">كلمة المرور</label>
          <div className="relative">
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-3 py-2.5 pr-10" autoComplete="new-password" minLength={10} required />
            <Lock className="w-4 h-4 text-slate-400 absolute right-3 top-3.5" />
          </div>
          <p className="text-xs text-slate-500 mt-1">يجب أن تتوافق كلمة المرور مع سياسة الأمان في المنصة.</p>
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1">تأكيد كلمة المرور</label>
          <input type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)}
            className="w-full border border-slate-300 rounded-lg px-3 py-2.5" autoComplete="new-password" required />
        </div>
        <button type="submit" disabled={loading}
          className="w-full bg-blue-600 text-white font-semibold py-2.5 rounded-lg hover:bg-blue-700 disabled:opacity-50">
          {loading ? 'جاري إنشاء الحساب...' : 'إنشاء الحساب والبدء'}
        </button>
        <p className="text-center text-sm text-slate-600">لديك حساب؟ <Link className="text-blue-700 font-semibold hover:underline" to="/login">تسجيل الدخول</Link></p>
      </form>
    </div>
  );
}
