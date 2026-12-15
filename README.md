# D506 Smart Service — GitHub Pages + Python/MySQL

ระบบยื่นคำขอ D506 เลือกอำเภอ → หน่วยบริการ → เติมรหัสอัตโนมัติ ยื่นคำขอใหม่/แก้ไข ติดตามผลด้วยรหัสส่วนตัว และจัดการคำขอสำหรับจังหวัด/IT/Admin

Backend อยู่ที่ [`backend/`](backend/) ใช้ฐานเดิม `YOUR_DATABASE` และตาราง `d506svc_*` ทั้ง 6 ตาราง รองรับแบบไม่มี Foreign Key โดยตรวจความสัมพันธ์ใน API
เมื่อรันบนเซิร์ฟเวอร์หน่วยงาน Backend เชื่อม MySQL ตรงที่ `127.0.0.1:3306` ส่วน SSH tunnel ใช้เปิดหน้าเว็บทดสอบจาก Windows

- **เริ่มทดสอบผ่าน SSH:** [docs/QUICK_START_TH.md](docs/QUICK_START_TH.md)
- **เปิด HTTPS/บริการถาวร:** [docs/SERVER_ADMIN_TH.md](docs/SERVER_ADMIN_TH.md)
- **รายการ API:** [docs/API.md](docs/API.md)
- **ผลทดสอบและข้อจำกัด:** [docs/TEST_REPORT.md](docs/TEST_REPORT.md)

ยังไม่มี URL HTTPS จริงของ API จึงเว้น `apiBaseUrl` ใน `config.js` ไว้ ให้ทดสอบผ่าน SSH tunnel ก่อน

## ตรวจโค้ด

```bash
python -m pip install -r backend/requirements.txt
python -m unittest discover -s backend/tests -v
node tests/test_frontend.cjs
```

การทดสอบอัตโนมัติใช้ SQLite ชั่วคราวผ่าน adapter ไม่แตะฐานหน่วยงาน ส่วน `backend/check_mysql.py` ตรวจ schema และ workflow บน MySQL ที่ตั้งค่าไว้ภายใน transaction แล้ว rollback

## หน้า GitHub Pages

หน้าเว็บผู้ยื่นคำขอสำหรับ repository `tockti2hospital-del/D506_service`

ที่อยู่ GitHub Pages ที่คาดว่าจะใช้หลังเปิด Pages:
https://tockti2hospital-del.github.io/D506_service/

ตั้ง `apiBaseUrl` ใน `config.js` เป็น URL HTTPS จริงของ Python API ก่อนใช้งาน
ใช้เฉพาะ origin เช่น `https://api.example.org` (เป็นตัวอย่าง ไม่ใช่ URL ที่ติดตั้งแล้ว)

API ต้องตั้ง `github_origins` เป็น `["https://tockti2hospital-del.github.io"]`
ไม่ใส่ `/D506_service/` ในรายการ origin เพราะ CORS ใช้เฉพาะ scheme และ host

ผู้ยื่นเลือกอำเภอ/หน่วยบริการ ส่งคำขอ และติดตามผลบน GitHub Pages
ปุ่มเจ้าหน้าที่เปิดหน้าล็อกอินที่ API server ซึ่งใช้ cookie ของโดเมนนั้นเอง

ไฟล์หน้าเว็บอยู่ที่ราก repository เปิด Settings → Pages → Deploy from a branch → main / (root)

ไฟล์นี้ไม่มีบัญชีหรือรหัสผ่าน MySQL/SSH และไม่เก็บข้อมูลคำขอใน repository
