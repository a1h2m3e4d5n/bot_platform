# منصة بناء وإدارة بوتات الذكاء الاصطناعي

مشروع يتكون من:
- Backend: Django وDjango REST Framework.
- Frontend: React وTypeScript وVite.
- قاعدة الإنتاج الافتراضية: PostgreSQL 16 مع pgvector.
- SQL Server ما زال مدعوماً كاختيار صريح لبيئة محلية قديمة عند ضبط `DB_ENGINE=sqlserver`.
- SQLite غير مدعوم، ولا يوجد انتقال تلقائي إلى قاعدة بيانات بديلة عند فشل الاتصال.

## 1. المحافظة على بيئة العمل الحالية

قبل استبدال ملفات مشروعك المحلي:
1. احتفظ بنسخة من مجلد `backend/.env` الحالي.
2. الكود القديم كان يملك قيمة `ENCRYPTION_KEY` افتراضية داخل `settings.py`، بينما ملف `.env` المرسل لا يحتوي عليها. قبل تشغيل النسخة الجديدة، انسخ القيمة القديمة من نسخة `settings.py` الأصلية إلى ملف `backend/.env` بهذا الاسم: `ENCRYPTION_KEY=...`. هذه الخطوة ضرورية حتى لا تفقد القدرة على فك مفاتيح Gemini وTelegram وWhatsApp المحفوظة سابقاً.
3. لا تغيّر قيمة مفتاح التشفير عند نقل قاعدة البيانات إلى PostgreSQL؛ استخدم القيمة نفسها في `.env` الخاص بالاستضافة.
4. إذا كانت بيئتك الحالية تستخدم SQL Server، اترك `DB_ENGINE=sqlserver` وإعدادات الاتصال الحالية في `backend/.env`. إعدادات Django الجديدة ما زالت تدعم ذلك.
5. لا ترفع `backend/.env` أو كلمات المرور أو ملفات المفاتيح إلى GitHub.

ملف `backend/.env.example` مثال لتشغيل Django مباشرة من جهازك. لا تستبدل ملفك الحالي به قبل نقل إعداداتك.

## 2. تشغيل المشروع محلياً باستخدام Docker وPostgreSQL

يتطلب Docker وDocker Compose.

من مجلد المشروع:
```bash
cp .env.example .env
```

عدّل `.env` وضع قيماً قوية وفعلية، خصوصاً:
- `DJANGO_SECRET_KEY`
- `POSTGRES_PASSWORD` و`DB_PASSWORD` (يجب أن تتطابقا في هذا الإعداد)
- `ENCRYPTION_KEY`
- `ADMIN_PASSWORD`
- `DJANGO_ALLOWED_HOSTS`

ثم شغّل:
```bash
docker compose up --build -d
```

الواجهة:
- http://localhost:3000

الخلفية:
- http://localhost:8000
- فحص الصحة: http://localhost:8000/health/

إيقاف الخدمات:
```bash
docker compose down
```

لا تستخدم `docker compose down -v` إلا إذا كنت تقصد حذف مجلد بيانات PostgreSQL الدائم.

## 3. قاعدة البيانات

PostgreSQL هي قاعدة البيانات الافتراضية والمستخدمة في Docker والإنتاج. عند تعذر الاتصال بها، يتوقف التطبيق عن بدء التشغيل ويظهر الخطأ في السجلات. لا يحاول التطبيق التحويل إلى SQL Server أو SQLite.

للتشغيل المحلي المباشر باستخدام SQL Server القديم، احتفظ في `backend/.env` بـ:
```env
DB_ENGINE=sqlserver
DB_HOST=اسم-الخادم
DB_NAME=bot_platform
DB_USER=اسم-المستخدم
DB_PASSWORD=كلمة-المرور
DB_DRIVER=ODBC Driver 17 for SQL Server
```
ويجب تثبيت متطلبات SQL Server الاختيارية من داخل مجلد backend:
```bash
pip install -r requirements-sqlserver.txt
```
كما يجب تثبيت تعريف Microsoft ODBC المناسب لنظام التشغيل.

لتشغيل Django محلياً باستخدام PostgreSQL بدلاً من SQL Server، اضبط `DB_ENGINE=postgresql` واجعل `DB_HOST=127.0.0.1` عند تشغيل قاعدة البيانات على جهازك.

### نقل بيانات SQL Server إلى PostgreSQL

لا يتم نسخ البيانات بين القاعدتين تلقائياً. إذا أردت نقل بيانات المنصة الحالية إلى PostgreSQL:
1. خذ نسخة احتياطية من قاعدة SQL Server.
2. تأكد أن `ENCRYPTION_KEY` في البيئة الجديدة هو نفس المفتاح القديم.
3. من بيئة SQL Server الحالية، صدّر البيانات:
```bash
cd backend
python manage.py dumpdata --natural-foreign --natural-primary --exclude contenttypes --exclude auth.permission --indent 2 > data-export.json
```
4. شغّل PostgreSQL الجديد ونفّذ الترحيلات.
5. انقل ملف التصدير إلى بيئة PostgreSQL ثم نفّذ:
```bash
python manage.py loaddata data-export.json
```
6. اختبر تسجيل الدخول وقراءة بيانات العملاء ومفاتيح التكامل قبل تحويل الاستخدام إلى PostgreSQL.

احتفظ بملف التصدير خارج GitHub واحذفه من مجلد المشروع بعد إتمام النقل والتحقق.

## 4. إعداد GitHub

ارفع المشروع إلى مستودع GitHub، وتأكد أن الملفات التالية لا تُرفع:
- `.env`
- `backend/.env`
- ملفات قواعد البيانات المحلية
- ملفات المفاتيح أو رموز API
- مجلدات `uploads` و`node_modules`

تم تجهيز:
- `.github/workflows/ci.yml`: اختبارات Django، فحص الترحيلات، فحص أخطاء Python الحرجة، بناء React، وبناء صور Docker.
- `.github/workflows/security.yml`: فحص ثغرات مكتبات Python وNPM.
- `.github/workflows/deploy.yml`: يعمل بعد نجاح CI على الفرع `main`، ويبني صور Docker ويرفعها إلى GHCR ثم ينشرها عبر SSH.
- `.github/dependabot.yml`: تحديثات دورية للاعتماديات وإجراءات GitHub.

ملاحظة: لم يكن بالإمكان إنشاء `frontend/package-lock.json` في بيئة تجهيز هذه النسخة لعدم توفر اتصال بمستودع NPM. تم تثبيت الإصدارات المباشرة في `package.json`، ويستخدم البناء `npm install`. قبل اعتماد الإصدارات الإنتاجية، شغّل `npm install` داخل `frontend` على جهاز متصل بالإنترنت، ثم أضف `package-lock.json` إلى GitHub، وبعدها يمكن تحويل أوامر البناء إلى `npm ci` للحصول على تثبيت مطابق تماماً في كل مرة.

## 5. أسرار GitHub المطلوبة للنشر

أضف القيم التالية في Settings → Secrets and variables → Actions:

- `DEPLOY_HOST`: عنوان خادم الاستضافة.
- `DEPLOY_USER`: مستخدم SSH.
- `DEPLOY_SSH_KEY`: المفتاح الخاص للاتصال.
- `DEPLOY_KNOWN_HOSTS`: بصمة/سطر known_hosts للخادم بعد التحقق منه.
- `DEPLOY_PATH`: مجلد المشروع على الخادم.
- `GHCR_USERNAME`: اسم مستخدم GitHub.
- `GHCR_READ_TOKEN`: رمز وصول يملك صلاحية قراءة حزم GHCR.

لا تضع أي قيمة سرية داخل ملفات Git.

## 6. تجهيز خادم الإنتاج لأول مرة

على خادم Linux:
1. ثبّت Docker Engine وDocker Compose plugin.
2. أنشئ مجلد النشر الذي ستستخدمه في `DEPLOY_PATH`.
3. انسخ `.env.example` إلى `.env` داخل مجلد النشر.
4. اضبط القيم الحقيقية في `.env`، بما فيها `DOMAIN` و`DJANGO_ALLOWED_HOSTS` و`CSRF_TRUSTED_ORIGINS` و`CORS_ALLOWED_ORIGINS`.
5. اجعل `DJANGO_DEBUG=False`.
6. استخدم كلمة مرور PostgreSQL قوية، واجعل `POSTGRES_PASSWORD` و`DB_PASSWORD` متطابقتين.
7. ضع `ENCRYPTION_KEY` القديم إذا كنت ستستورد بيانات تحتوي على أسرار مشفرة.
8. افتح المنفذين 80 و443 في جدار الحماية.
9. وجّه سجل DNS للنطاق إلى عنوان الخادم.
10. أضف أسرار GitHub السابقة، ثم ادفع تحديثاً إلى `main`.

بعد نجاح CI، سيقوم Workflow ببناء الصور ورفعها ونشرها.

## 7. التحقق والتراجع

- الخلفية تعرض حالة قاعدة البيانات في `/health/`.
- Docker Compose ينتظر جاهزية PostgreSQL قبل تشغيل Django.
- سكربت `scripts/deploy_remote.sh` ينتظر فحوص الصحة بعد التحديث.
- إذا فشل فحص الإصدار الجديد، يحاول السكربت إعادة تشغيل صور الإصدار السابق.
- احتفظ بنسخ احتياطية دورية من PostgreSQL ومجلد `uploads`؛ تراجع صور Docker لا يعيد بيانات قاعدة البيانات إلى حالتها السابقة.

## 8. ملاحظات تشغيلية مهمة

- مجلد `uploads` وبيانات PostgreSQL محفوظان في Docker volumes.
- ملفات Django static (بما فيها لوحة Django الإدارية) تقدم عبر WhiteNoise.
- أنشئ نسخة احتياطية باستخدام `sh scripts/backup_production.sh`، ثم انسخ الناتج إلى مكان خارج الخادم.
- لا تحذف volumes عند تحديث التطبيق.
- يجب أن تكون قاعدة PostgreSQL مبنية بصورة تدعم pgvector.
- يجب أن تكون أبعاد تضمينات Gemini المستخدمة 768 لتتوافق مع نوع العمود `vector(768)`.
- معالجة مصادر المعرفة حالياً تستخدم خيوط تنفيذ داخل عملية Django؛ لذلك يوصى لاحقاً بنقلها إلى عامل مهام مستقل قبل زيادة حجم الاستخدام.
