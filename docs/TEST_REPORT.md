# ผลทดสอบและสถานะ

ผ่านในสภาพแวดล้อมพัฒนา: **41 unittest** และ frontend DOM harness

- ยื่น/ติดตามคำขอ เลือกหน่วยตรงอำเภอ รหัสนำศูนย์/GA0000022 ตรวจข้อมูล สิทธิ์จังหวัด/IT/Admin session/CSRF ลำดับสถานะและ SLA
- คำขอกับประวัติอยู่ใน transaction เดียว rollback เมื่อเขียนประวัติไม่สำเร็จ รวมตัวตรวจ MySQL ที่กั้น commit
- Public CORS: exact origin, preflight, token หมดอายุ/ผิด origin, cookie-free และไม่เปิด staff API
- HTTP ผ่าน Waitress จริงบน loopback: ยื่นคำขอ ล็อกอิน เปลี่ยนจน done ติดตาม และ logout โดยใช้ SQLite ชั่วคราวผ่าน adapter
- Forwarded headers ถูกใช้เฉพาะ trusted proxy และตรวจ Host ตาม public API ที่ตั้งไว้
- ตัวตรวจ HTTPS ทดสอบกับ Flask routes ผ่าน test client รวมกรณี CORS/cookie ผิด ไม่ใช่การทดสอบใบรับรอง public จริง
- ไฟล์ส่งผู้ดูแลใช้ path/พอร์ตจริง ไม่มี secret และปฏิเสธค่า URL/ชื่อผู้ใช้ที่ไม่ถูกต้อง
- Frontend harness ผ่าน selector, public API, staff link และ missing-config/HTTP errors; Python syntax compile ผ่าน

การรันท้องถิ่นใช้ Python 3.12 และ Node 24 ไม่ใช่เครื่องหน่วยงาน
ผู้ใช้ทดสอบ API probe บนหน่วยงานแล้ว SELECT 1 ผ่านฐาน YOUR_DATABASE ที่ 127.0.0.1:3306 และเรียกจาก Windows ผ่าน SSH tunnel ได้

ยังต้องรันบนเครื่องจริง: install.py กับ Python 3.14, check_mysql.py ของ 6 ตารางจริง, ส่งคำขอสมมติผ่านเว็บเพื่อตรวจ commit จริง และทดสอบหน้าจัดการ
ตัวติดตั้งรองรับ missing ensurepip/การระบุ offline wheelhouse แต่ยังไม่ได้รัน installer บนหน่วยงานจากสภาพแวดล้อมนี้
SSH จากสภาพแวดล้อมพัฒนาไปหน่วยงานไม่ได้ (Network is unreachable) จึงยังไม่ได้ติดตั้ง service หรือ HTTPS จริง
ผู้ใช้เลือกให้ทดสอบ SSH tunnel ก่อนระหว่างรอติดต่อผู้ดูแล หน้า GitHub ยังไม่มี API URL
อีเมล Push และสรุป LINE ยังไม่ได้ต่อบริการส่งจริง
