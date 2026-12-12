import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Bot, Lock, Mail } from 'lucide-react';
import api from '../services/api';

export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const res = await api.post('/auth/login', { email, password });
      const token = res.data?.access_token || res.data?.token;
      if (!token) {
        setError('لم يتم استلام رمز الدخول من الخادم');
        return;
      }
      localStorage.setItem('token', token);
      navigate('/', { replace: true });
    } catch (err: any) {
      setError(err.response?.data?.detail || 'البريد الإلكتروني أو كلمة المرور غير صحيحة');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-900 via-slate-800 to-blue-950 p-4 auth-shell" dir="rtl">
      <form onSubmit={handleSubmit} className="bg-white p-8 rounded-2xl shadow-xl w-full max-w-md space-y-5 auth-card">
        <div className="flex flex-col items-center text-center space-y-2">
          <div className="w-14 h-14 rounded-2xl bg-blue-600 text-white flex items-center justify-center shadow-md">
            <Bot className="w-8 h-8" />
          </div>
          <h1 className="text-2xl font-bold text-slate-800">منصة إدارة البوتات الذكية</h1>
          <p className="text-sm text-slate-500">سجل الدخول لإدارة مساحة عملك وبوتاتك</p>
        </div>

        {error && <div className="p-3 bg-red-50 border border-red-200 text-red-700 rounded-lg text-sm">{error}</div>}

        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1">البريد الإلكتروني</label>
          <div className="relative">
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-3 py-2.5 pr-10 focus:outline-none focus:ring-2 focus:ring-blue-500"
              placeholder="name@example.com" autoComplete="username" required />
            <Mail className="w-4 h-4 text-slate-400 absolute right-3 top-3.5" />
          </div>
        </div>

        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1">كلمة المرور</label>
          <div className="relative">
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-3 py-2.5 pr-10 focus:outline-none focus:ring-2 focus:ring-blue-500"
              autoComplete="current-password" required />
            <Lock className="w-4 h-4 text-slate-400 absolute right-3 top-3.5" />
          </div>
        </div>

        <button type="submit" disabled={loading}
          className="w-full bg-blue-600 text-white font-semibold py-2.5 rounded-lg hover:bg-blue-700 transition disabled:opacity-50">
          {loading ? 'جاري تسجيل الدخول...' : 'دخول إلى لوحة التحكم'}
        </button>
        <p className="text-center text-sm text-slate-600">
          ليس لديك حساب؟ <Link className="text-blue-700 font-semibold hover:underline" to="/register">إنشاء حساب جديد</Link>
        </p>
      </form>
    </div>
  );
}
