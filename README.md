# D506 Smart Service

หน้าเว็บผู้ยื่นคำขอสำหรับ repository `tockti2hospital-del/D506_service`

ที่อยู่ GitHub Pages ที่คาดว่าจะใช้หลังเปิด Pages:
https://tockti2hospital-del.github.io/D506_service/

ตั้ง `apiBaseUrl` ใน `config.js` เป็น URL HTTPS จริงของ Python API ก่อนใช้งาน
ใช้เฉพาะ origin เช่น `https://api.example.org` (เป็นตัวอย่าง ไม่ใช่ URL ที่ติดตั้งแล้ว)

API ต้องตั้ง `github_origins` เป็น `["https://tockti2hospital-del.github.io"]`
ไม่ใส่ `/D506_service/` ในรายการ origin เพราะ CORS ใช้เฉพาะ scheme และ host

ผู้ยื่นเลือกอำเภอ/หน่วยบริการ ส่งคำขอ และติดตามผลบน GitHub Pages
ปุ่มเจ้าหน้าที่เปิดหน้าล็อกอินที่ API server ซึ่งใช้ cookie ของโดเมนนั้นเอง

อัปโหลดเฉพาะเนื้อหาในโฟลเดอร์ `github-pages` ให้ `index.html` อยู่ที่รากของ repository
แล้วเปิด Settings → Pages → Deploy from a branch → main / (root)

ไฟล์นี้ไม่มีบัญชีหรือรหัสผ่าน MySQL/SSH และไม่เก็บข้อมูลคำขอใน repository
