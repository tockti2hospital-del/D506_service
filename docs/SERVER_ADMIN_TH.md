# เปิด API ผ่าน HTTPS และเริ่มอัตโนมัติ

สำหรับผู้ดูแลที่มีสิทธิ์จัดการ DNS, web server และ service บัญชี `appuser` ใช้ sudo ไม่ได้ จึงทดสอบ SSH tunnel ระหว่างรอ
คำสั่ง sudo ด้านล่างให้ผู้ดูแลระบบดำเนินการ

| ส่วน | ตำแหน่ง |
|---|---|
| หน้าผู้ยื่น | `https://tockti2hospital-del.github.io/D506_service/` เมื่อเปิด Pages แล้ว |
| API/เจ้าหน้าที่ | origin HTTPS เฉพาะของแอปที่ผู้ดูแลกำหนด |
| Waitress | `127.0.0.1:8765` |
| MySQL | `127.0.0.1:3306`, ฐาน `YOUR_DATABASE` |
| App ตามคู่มือทดสอบ | `/home/appuser/d506-service-test/D506_service-main/backend` |

แอปต้องอยู่ราก origin ไม่ mount หลัง path เช่น `/d506` ไม่ต้องเปิดพอร์ต MySQL หรือ Waitress ออกภายนอก
URL `https://api.example.org` ด้านล่างเป็นตัวอย่าง ต้องแทนด้วยชื่อจริงก่อนรัน

## สร้างไฟล์ส่งผู้ดูแลจากตำแหน่งจริง

เจ้าของแอปรันหลังทดสอบตาม QUICK_START_TH.md ผ่าน:

```bash
cd ~/d506-service-test/D506_service-main/backend
.venv/bin/python prepare_service.py --user appuser --api-url https://api.example.org
```

ไฟล์อยู่ที่ `instance/deploy/`: `d506-smart-service.service`, `nginx-https-location.conf`, `nginx-site.example.conf`, `Caddyfile`, `config.js`
ถ้ายังไม่มีโดเมน รันโดยไม่ใส่ --api-url จะได้เฉพาะ unit และ proxy snippet ยังไม่สร้าง URL สมมติ
คำสั่งนี้สร้างไฟล์เท่านั้น ไม่แก้ DNS, firewall, service หรือเปิด HTTPS

## Reverse proxy และใบรับรอง

ผู้ดูแลกำหนด DNS และใบรับรองที่เบราว์เซอร์ทั่วไปเชื่อถือ ใช้ Nginx หรือ Caddy อย่างใดอย่างหนึ่ง
รวม site block ที่สร้างให้เข้า configuration เดิม ไม่แทนไฟล์ของเว็บไซต์อื่นทั้งหมด
Nginx example ต้องแก้ path ใบรับรองก่อน `nginx -t`; Caddy ต้องมี public DNS และ ACME challenge เข้าถึงเครื่องได้ก่อนใช้ HTTPS อัตโนมัติ
ตรวจ syntax ด้วย nginx -t หรือ caddy validate ตามระบบที่เลือกก่อน reload

proxy อยู่เครื่องเดียวกัน เชื่อมจาก `127.0.0.1` ส่ง Host โดเมนแอป และเขียน X-Forwarded-For/Proto เองตามไฟล์ตัวอย่าง Waitress เชื่อ proxy เฉพาะ 127.0.0.1 หนึ่งชั้น
ถ้ามีหลายชั้นให้ปรับตาม topology จริง ไม่ใช้ trusted_proxy='*'
ให้ Flask จัด CORS ไม่เพิ่ม wildcard/credentialed CORS ที่ proxy และไม่เปิด CORS ให้ staff routes

อ้างอิง: [Waitress](https://docs.pylonsproject.org/projects/waitress/en/stable/reverse-proxy.html), [Caddy HTTPS](https://caddyserver.com/docs/automatic-https), [Caddy reverse_proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

## เปิด production mode และ systemd

เจ้าของแอปรัน:

```bash
.venv/bin/python configure.py --github --https --api-url https://api.example.org --github-origin https://tockti2hospital-del.github.io
.venv/bin/python manage.py stop
```

ผู้ดูแลรันจาก backend:

```bash
sudo install -m 0644 instance/deploy/d506-smart-service.service /etc/systemd/system/d506-smart-service.service
sudo systemctl daemon-reload
sudo systemctl enable --now d506-smart-service.service
sudo systemctl is-active d506-smart-service.service
sudo systemctl is-enabled d506-smart-service.service
```

ต้องได้ active/enabled ไม่เปิด manage.py start ซ้ำ เมื่ออัปเดตใช้ systemctl restart เฉพาะ d506-smart-service
ถ้าเครื่องไม่ใช้ systemd ให้ใช้ process manager ของหน่วยงานที่เริ่มหลัง reboot ได้

## ตรวจ HTTPS และเชื่อม GitHub Pages

จาก Windows ใช้ Python รันตัวตรวจได้โดยไม่ต้องติดตั้ง Flask:

```powershell
py backend/check_https.py --url https://api.example.org
```

ตรวจ health, master, facilities, CORS preflight, cookie flags และ staff authorization โดยไม่ยื่น/แก้คำขอ ต้องได้ HTTPS CHECK OK
configure.py สร้าง `config.js` ที่รากโปรเจกต์ด้วย ให้นำเฉพาะไฟล์นี้ commit กลับ GitHub หลังตรวจ HTTPS ผ่าน
Origin GitHub ต้องไม่มี `/D506_service/` และ URL API ใน config.js ไม่มี `/api`
`instance/config.json` มีรหัสฐาน สิทธิ์ 0600 อยู่เฉพาะเซิร์ฟเวอร์

เปิด Pages ที่ Settings → Pages → Deploy from a branch → main → /(root) หากยังไม่เปิดใช้
ทดสอบ GitHub Pages ยื่น/ติดตามคำขอ ปุ่ม staff เปิด API /#staff ล็อกอิน/เปลี่ยนสถานะได้ ปิด tunnel/Windows แล้ว HTTPS ยังใช้งานได้ และ restart เฉพาะ D506 service แล้วกลับมาได้
บันทึกภายในและเลขบัตรเต็มต้องไม่ปรากฏในหน้าติดตามสาธารณะ

ขั้นเตรียมโค้ดยังไม่ได้เปิด HTTPS บนเครื่องจริง
